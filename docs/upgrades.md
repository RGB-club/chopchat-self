# Updates & versioning

Three separate things update in this stack, and only one of them is automatic:

| Channel | How it arrives | Automatic? |
|---|---|---|
| **Knowledge data** (forum snapshots) | knowledge-base-sync pulls a *signed* snapshot weekly into a **new** Qdrant collection, then atomically re-points the alias. Chat keeps serving the previous snapshot during the swap. | Yes (registered mode) |
| **Stack releases** (compose pins, image tags, this repo) | Git tag + this changelog. You apply it: `git pull && ./scripts/upgrade.sh`. | No — on purpose |
| **Open WebUI upstream** | Arrives as a new `chopchat-owui` image (upstream release + our backend patches), pinned in `compose.yaml` by a stack release after testing. | No |

The design rule: **a self-host stack only changes when its operator changes
it**, except for knowledge *data*, which is signed, versioned and
non-breaking by construction.

## Compatibility matrix

Every stack release declares what it was tested against. Current release
(**v0.5.0**):

| Component | Pinned in | Version | Notes |
|---|---|---|---|
| knowledge-base-sync (agent) | `.env` / `compose.yaml` | `v0.3.12` | enforces the manifest's stack floors; installs the plugin window's connections |
| knowledge-gateway | `.env` / `compose.yaml` | `v0.3.8` | serves the OWUI filter, the window connections + `X-Gateway-Version` |
| rerank-service | `.env` / `compose.yaml` | `v0.3.8` | local rerankers; set `KNOWLEDGE_RERANK_PROVIDER=none` to run without |
| open-webui | `compose.yaml` (`OPENWEBUI_IMAGE` overrides) | `chopchat-owui:v0.13.5-3` | Open WebUI **0.13.5** + our backend patches (coding agents as chat models, complete account deletion) and our model picker; branding unchanged |
| relay | `compose.yaml` (`RELAY_IMAGE` overrides) | `chopchat-relay:v0.1.4` | local mode: the plugin's chat window ↔ this PC |
| qdrant | `.env` | `v1.20.0` | must be at or above the hosted Qdrant the snapshots come from (1.20.0 since 2026-11-18); a `.env` that still says `v1.19.0` overrides this default — change it there |
| ollama | `.env` | `0.12.6` | embeddings only — its model must match the snapshots |
| postgres (studio) | `compose.yaml` | `16.15-alpine` | |
| valkey (studio) | `compose.yaml` | `8.1.12-alpine` | |

### The stack floors (how we protect you from a bad exchange)

When we must ship a breaking change, the published knowledge manifest gains
**floors** — `min_stack_version` (knowledge-base-sync) and `min_gateway_version`
(gateway). knowledge-base-sync compares them against its own version and the gateway's
`X-Gateway-Version` header **before** applying a new snapshot:

- too old → the cycle refuses, logs the exact update command, and the
  previously applied snapshot keeps serving. The next cycle retries.
- already applied → still serving; the floor only guards the *exchange* of
  versions, not the running one.
- gateway version unknown (auth-protected filters, older gateway) → the
  gateway floor is skipped; only an explicitly older version blocks.

## The update flow

```bash
git pull --ff-only      # compose pins + docs
./scripts/upgrade.sh    # preflight → pull → up -d → post-checks
```

If your clone dropped the executable bit: `bash scripts/upgrade.sh` works
identically.

`scripts/upgrade.sh` in detail:

1. **Preflight** — `docker compose config -q` validates `.env` first. A new
   required variable fails here, before a half-applied rollout.
2. **Studio reminder** — with `.env.studio` present it reminds you to back up
   the Postgres/Qdrant volumes (OWUI majors run their own migrations).
3. **Repo pull** — `git pull --ff-only`. The versions in `compose.yaml` *are*
   the release; images follow.
   **Version pins in `.env`** (`GATEWAY_IMAGE`, `RERANK_IMAGE`,
   `OPENWEBUI_IMAGE`, `RELAY_IMAGE`, `KNOWLEDGE_BASE_SYNC_IMAGE`,
   `QDRANT_VERSION`, `OLLAMA_VERSION`, `GATEWAY_VERSION`) override the
   release and survive every update. The script lists each one that differs
   from the new release and offers to comment it out (backup
   `.env.bak-<time>`); `--fix-pins` does that without asking. Keep a pin only
   on purpose, e.g. a digest you verified.
4. **`docker compose pull` + `up -d --remove-orphans`** — only changed
   containers recreated, and containers for renamed or removed services
   (e.g. `kb-sync` → `knowledge-base-sync` in 0.4.0) are retired; volumes
   (Qdrant, OWUI data, knowledge-base-sync state, attribution ledger) persist,
   though a *renamed* volume starts empty.
5. **Post-checks** — gateway `http://127.0.0.1:8001/health` and the knowledge-base-sync
   log tail (version, last cycle result, any stack-update hint).

`--dry-run` shows the plan without changing anything. `--no-pull` applies when
you already pulled the repo.

## What counts as a breaking change

Handled in the changelog and *never* silently:

- **New required `.env` variables** — fail fast (`compose.yaml` uses `:?`),
  called out under **Upgrade notes**, visible against `.env.example`.
- **Embedding model change** — knowledge-base-sync refuses mismatched snapshots by design;
  a release that changes models says so and explains the rebuild.
- **New/renamed services** (a new compose service, a renamed volume) —
  changelog migration note; volumes are never reused under a new meaning.
- **OWUI major upgrades** — pinned only after the smoke path passes:
  filter install, a RAG turn with the Contributors chip, the requery
  decision, the wizard MCP. Your uploads/users always survive (the volumes
  stay); the *chat UI* version is what we are cautious about.

## Opting ahead of the tested Open WebUI

The chat runs `chopchat-owui`: a pinned upstream Open WebUI release plus our
backend patches. A new upstream release reaches you as a new image in a stack
release, once it has passed the smoke path above.

You can point `OPENWEBUI_IMAGE` at a stock upstream image instead (e.g.
`ghcr.io/open-webui/open-webui:v0.14.0`). Then you are the tester, and you
lose what the patches add: coding agents (Claude Code, Codex …) as models in
the plugin's chat window. Never move to an *older* Open WebUI than the one
the stack pins: its database migrations do not go backwards.

## Rolling back

```bash
git checkout <previous tag>   # e.g. v0.2.0
./scripts/upgrade.sh --no-pull
```

- The **stack** rolls back with the tag (compose pins + images).
- **Knowledge data does not roll back**: Qdrant collections are immutable per
  version and knowledge-base-sync never re-applies an older version. After a rollback the
  alias keeps pointing at the newest snapshot that was applied.
- If a *new* snapshot was the problem, wait for the fix release — the floors
  prevent old stacks from applying snapshots they can't use, not the reverse.

## Knowing an update exists

knowledge-base-sync logs `stack update available: this stack runs knowledge-base-sync X, latest is Y`
once per cycle (weekly cadence — no nagging), and its health endpoint reports
the same:

```bash
docker compose exec knowledge-base-sync python - <<'PY'
import json, urllib.request
print(json.load(urllib.request.urlopen("http://localhost:8080/healthz")))
# {"status": "up_to_date", "agent_version": "0.3.12",
#  "applied_version": "2026-09-06T04:00:00Z", "stack_update": {...} | null, ...}
PY
```

Open WebUI's own update notice is **off** (`ENABLE_VERSION_UPDATE_CHECK=false`
in `compose.yaml`): the stack, not Open WebUI, decides when the chat version
moves, and an in-app prompt would only invite an untested upgrade. "See what's
new" in Settings -> About still opens the bundled changelog. Set
`ENABLE_VERSION_UPDATE_CHECK=true` in `.env` and restart Open WebUI to see its
release check again.
