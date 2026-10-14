# Changelog

All notable changes to the ChopChat self-host stack. The stack never
auto-updates: **`git pull` + `./scripts/upgrade.sh`** applies a release (see
[docs/upgrades.md](docs/upgrades.md)). Knowledge *data* is separate — it
updates weekly by itself (signed snapshots, atomic alias swap) and never
requires a stack release.

Image pins live in `compose.yaml` (overridable in `.env`); `.env.example`
always matches the current release — after an update, diff your `.env`
against it for new options.

## [0.3.0] — 2026-10-14

### Added

- **Stack compatibility gate.** The signed knowledge manifest can now carry
  `min_stack_version` / `min_gateway_version`. A stack below those floors
  refuses a *new* snapshot (nothing is touched, the previous snapshot keeps
  serving) and logs the exact update command. Previously: an old stack
  applied snapshots it could not fully use.
- **"Update available" signal.** The manifest's `stack_release` pointer is
  logged once per cycle, and `GET /healthz` on the kb-sync container now
  reports `agent_version` + `stack_update`. Informational only — nothing
  ever auto-updates.
- **`scripts/upgrade.sh`** — the supported update flow: `.env` preflight
  (`docker compose config -q`), studio-profile backup reminder,
  `git pull --ff-only`, image pull, rollout, post-checks (gateway `/health`,
  kb-sync logs). `--dry-run` shows the plan.
- **`docs/upgrades.md`** — versioning policy, compatibility matrix,
  breaking-change handling, rollback.
- The gateway reports its own version (`GATEWAY_VERSION` → `/health` +
  `X-Gateway-Version` header on `/v1/filters/{id}`), which is what the
  compatibility gate reads.

### Changed

- kb-sync default pin `v0.2` → **`v0.3`** (the gate needs the new agent).
- The OWUI filter is served with the gateway version alongside the filter
  version (one artifact, same as before).

### Upgrade notes

- Nothing to migrate. Run `./scripts/upgrade.sh`; kb-sync restarts on the
  v0.3 image. If your pinned `GATEWAY_IMAGE` is older than the current
  release, set `GATEWAY_VERSION` in `.env` to the tag you actually run, so
  the version reports are honest.

## [0.2.0] — 2026-10-01

### Added

- Full retrieval stack by default: the **knowledge gateway** (hybrid search,
  reranking, requery decision, Contributors chip) + **rerank service** —
  the same images the hosted service runs. The gateway also serves the OWUI
  retrieval filter, so filter and gateway can never drift.
- **Anonymous bootstrap**: the first snapshot downloads without an account;
  registration (free) is only what enables automatic weekly updates.
- Studio profile (`--profile studio`): Postgres + Valkey for scaled OWUI.
- `ollama-init` one-shot service: the embedding model exists before chat's
  first query.

## [0.1.0] — 2026-09-21

### Added

- Initial stack: Open WebUI + Qdrant + CPU Ollama (embeddings) + the
  kb-sync agent that pulls, verifies (Ed25519) and atomically installs
  knowledge snapshots.
