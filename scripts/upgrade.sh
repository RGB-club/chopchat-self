#!/usr/bin/env bash
# Safe update of the ChopChat self-host stack.
#
# What this does, in order:
#   1. preflight: `docker compose config -q` validates .env BEFORE anything
#      changes (missing required vars fail here, not half-applied)
#   2. backs up the OWUI SQLite database (default profile), or reminds you
#      to back up Postgres/Qdrant first (studio profile)
#   3. git pull --ff-only the repo (compose pins + docs move in lockstep)
#   4. docker compose pull (new image versions)
#   5. docker compose up -d --remove-orphans (changed containers recreated;
#      containers from renamed/removed services retired)
#   6. post-checks: gateway /health, knowledge-base-sync logs
#
# Knowledge DATA is not touched here: knowledge-base-sync updates snapshots by itself
# (weekly, signed, atomic alias swap).
#
# Usage:   ./scripts/upgrade.sh            # interactive update
#          ./scripts/upgrade.sh --dry-run  # show the plan, change nothing
#          ./scripts/upgrade.sh --no-pull  # skip git pull (you pulled already)
#          ./scripts/upgrade.sh --fix-pins # comment out stale version pins in .env without asking
#
# Rollback: git checkout <previous tag> && ./scripts/upgrade.sh --no-pull
# (see docs/upgrades.md — the stack, not the knowledge data, rolls back).

set -euo pipefail

cd "$(dirname "$0")/.."

DRY_RUN=0
DO_PULL=1
FIX_PINS=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --no-pull) DO_PULL=0 ;;
    --fix-pins) FIX_PINS=1 ;;
    *) echo "unknown flag: $arg" >&2; exit 2 ;;
  esac
done

say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
warn() { printf '\033[33m! %s\033[0m\n' "$*"; }

# ── 1. preflight — never change a stack we cannot validate ────────────────────
say "preflight"
if [ ! -f compose.yaml ]; then
  echo "compose.yaml not found — run this from the self-host repo root." >&2
  exit 1
fi
if [ ! -f .env ]; then
  warn ".env missing — copy .env.example to .env and fill it in first."
  exit 1
fi
if ! docker compose config -q; then
  echo "compose config failed — .env is incomplete (see the error above)." >&2
  exit 1
fi
echo "compose config OK"

# ── 2. studio profile: databases persist across upgrades — back them up ───────
if [ -f .env.studio ]; then
  say "studio profile detected"
  warn "You are running the scaled profile (Postgres + Valkey)."
  warn "Back up the database volumes BEFORE upgrading (an OWUI major bump runs"
  warn "its own migrations):"
  echo "    docker compose --profile studio exec postgres \\"
  echo "      pg_dump -U \"\$POSTGRES_USER\" \"\$POSTGRES_DB\" > pg-backup-\$(date +%F).sql"
  echo "    docker compose exec qdrant tar czf - /qdrant/storage > qdrant-backup-\$(date +%F).tar.gz"
  warn "Qdrant knowledge collections are rebuildable from snapshots; the OWUI"
  warn "database (uploads, users) is not."
  if [ "$DRY_RUN" = "0" ]; then
    read -r -p "Backup done? [y/N] " answer
    case "$answer" in
      y|Y) ;;
      *) echo "aborted — no changes were made."; exit 1 ;;
    esac
  fi
else
  # Default profile: OWUI keeps users, chats and uploads in SQLite inside the
  # owui_data volume. Open WebUI releases can migrate that schema, and a
  # migrated database does not open on an older release, so keep a copy that
  # a rollback can restore (see docs/upgrades.md → Rolling back).
  backup="owui-webui-$(date +%Y%m%d-%H%M%S).db"
  # Open WebUI runs SQLite in WAL mode: recent writes sit in webui.db-wal, so
  # a plain copy of webui.db can miss them. SQLite's online backup (run in the
  # container, which has Python) writes one consistent file; the plain copy
  # stays as the fallback for a stopped container.
  sqlite_backup="import sqlite3; s = sqlite3.connect('/app/backend/data/webui.db'); d = sqlite3.connect('/tmp/webui-backup.db'); s.backup(d); d.close(); s.close()"
  if [ "$DRY_RUN" = "1" ]; then
    echo "would copy the OWUI SQLite database to ./$backup"
  elif docker compose exec -T open-webui python -c "$sqlite_backup" >/dev/null 2>&1 \
      && docker compose cp open-webui:/tmp/webui-backup.db "./$backup" 2>/dev/null; then
    docker compose exec -T open-webui rm -f /tmp/webui-backup.db >/dev/null 2>&1 || true
    say "OWUI database backed up to ./$backup"
  elif docker compose cp open-webui:/app/backend/data/webui.db "./$backup" 2>/dev/null; then
    say "OWUI database copied to ./$backup (container stopped: plain copy)"
  else
    warn "could not copy the OWUI database (first install, or the container is"
    warn "gone) — continuing without a backup."
  fi
fi

# ── 3. repo update — compose pins are the release ──────────────────────────────
if [ "$DO_PULL" = "1" ]; then
  say "repo update"
  if [ -d .git ]; then
    BEFORE=$(git rev-parse --short HEAD)
    git pull --ff-only
    AFTER=$(git rev-parse --short HEAD)
    if [ "$BEFORE" = "$AFTER" ]; then
      echo "no repo changes (image pins unchanged — you may still be behind on IMAGES)"
    fi
    echo "release notes: $(git describe --tags --abbrev=0 2>/dev/null || echo 'untagged') — see CHANGELOG.md"
  else
    warn "not a git checkout — update compose.yaml / .env.example manually,"
    warn "or re-clone the release you want."
  fi
fi

# ── 3b. version pins in .env — they override the release ────────────────────
# compose.yaml carries each image version as ${VAR:-default}. A VAR left in
# .env (older .env.example files set them all) wins over the new default, so
# the stack would update its code but keep old images: e.g. a gateway that
# cannot serve the plugin window's connections. Found and offered here.
PIN_VARS="GATEWAY_IMAGE RERANK_IMAGE KNOWLEDGE_BASE_SYNC_IMAGE OPENWEBUI_IMAGE RELAY_IMAGE QDRANT_VERSION OLLAMA_VERSION GATEWAY_VERSION"
stale=""
for var in $PIN_VARS; do
  have=$(sed -n "s/^${var}=//p" .env | tail -n 1 | tr -d '\r"'"'")
  [ -n "$have" ] || continue
  want=$(sed -n "s/.*\${${var}:-\([^}]*\)}.*/\1/p" compose.yaml | head -n 1)
  if [ -n "$want" ] && [ "$have" != "$want" ]; then
    stale="$stale $var"
    warn "$var=$have in .env overrides this release's $want"
  fi
done
grep -q '^OPENWEBUI_VERSION=' .env && { stale="$stale OPENWEBUI_VERSION"; warn "OPENWEBUI_VERSION in .env is no longer used (Open WebUI comes from compose.yaml)"; }
if [ -n "$stale" ]; then
  if [ "$DRY_RUN" = "1" ]; then
    echo "would offer to comment out:$stale"
  elif [ "$FIX_PINS" = "1" ] || [ -t 0 ]; then
    answer=y
    [ "$FIX_PINS" = "1" ] || read -r -p "Comment these out in .env so this release's versions apply? (a pin you set on purpose: answer n) [Y/n] " answer
    case "$answer" in
      n|N) warn "keeping your pins — this stack keeps the images they name" ;;
      *)
        cp .env ".env.bak-$(date +%Y%m%d-%H%M%S)"
        for var in $stale; do sed -i.tmp "s/^${var}=/# ${var}=/" .env && rm -f .env.tmp; done
        say "pins commented out (backup: .env.bak-*)" ;;
    esac
  else
    warn "not interactive: pins kept. Run with --fix-pins, or comment them out in .env (see .env.example)."
  fi
fi

# ── 4+5. apply ────────────────────────────────────────────────────────────────
say "image pull"
docker compose pull

say "resolved pins (what will run)"
docker compose config --images 2>/dev/null || true

if [ "$DRY_RUN" = "1" ]; then
  say "dry run — nothing was recreated"
  exit 0
fi

say "rolling out"
docker compose up -d --remove-orphans

# ── 6. post-checks ────────────────────────────────────────────────────────────
say "post-checks"
# The port the stack publishes: .env's GATEWAY_PORT (compose reads it from
# there, the shell does not), else the default.
GATEWAY_PORT=$(sed -n 's/^GATEWAY_PORT=//p' .env | tail -n 1 | tr -d '\r"'"'")
GATEWAY_PORT="${GATEWAY_PORT:-8001}"
if command -v curl >/dev/null 2>&1; then
  echo "gateway /health:"
  # A recreated gateway needs a few seconds before it answers.
  ok=0
  for _ in $(seq 1 30); do
    if curl -fsS "http://127.0.0.1:${GATEWAY_PORT}/health" 2>/dev/null; then ok=1; echo; break; fi
    sleep 2
  done
  [ "$ok" = "1" ] || warn "gateway did not answer on port ${GATEWAY_PORT} within 60s — docker compose logs knowledge-gateway"
else
  warn "curl not found — check http://127.0.0.1:${GATEWAY_PORT}/health manually"
fi
echo
echo "knowledge-base-sync (version + last cycle):"
docker compose logs --tail=15 knowledge-base-sync 2>/dev/null | grep -E "knowledge-base-sync [0-9]|cycle result|stack update|ERROR" || \
  docker compose logs --tail=15 knowledge-base-sync

say "done"
echo "Rollback if something is wrong:"
echo "    git checkout <previous tag> && ./scripts/upgrade.sh --no-pull"
echo "Details: docs/upgrades.md"
