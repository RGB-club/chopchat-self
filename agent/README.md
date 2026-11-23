# knowledge-base-sync agent

Self-host side synchroniser: pulls signed Qdrant collection snapshots from the
knowledge API, installs them into the local Qdrant via atomic alias swaps,
keeps the Ollama embedding model pinned to the manifest, and keeps the OWUI
retrieval filter current.

Runs in two modes: **registered** (an API key in .env — pulls on every cycle,
weekly by default) and **anonymous bootstrap** (no key — pulls exactly once
per process run so the first install works without registration, then idles;
`docker compose restart knowledge-base-sync` is the manual update check).

## The filter comes from the gateway

There is no vendored filter in this repo. On every cycle the agent fetches the
retrieval filter from the local knowledge gateway
(`GET {KNOWLEDGE_GATEWAY_URL}/v1/filters/{func_id}`), verifies the served
checksum, installs/updates it in OWUI and points its `KNOWLEDGE_GATEWAY_URL`
valve at the local gateway (requery decision on). Hosted and self-host stacks
therefore run the same filter bytes, by construction — the drift that a copied
file produced is impossible.

If the gateway cannot serve the filter (down, wrong image), the agent logs one
warning and keeps the previously installed function: the stack keeps serving
the last snapshot, and the next cycle retries.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Tests are hermetic — fakes for Qdrant/Ollama/OWUI plus a stubbed gateway
response, no network, no Docker needed.

## Build & publish

Handled by `.github/workflows/publish-agent.yml` (tests → GHCR `v0.3` tag on
main, `latest` on releases). Manual build:

```bash
docker build -t ghcr.io/rgb-club/knowledge-base-sync-chopchat:v0.3 .
```

## Configuration (environment)

| Variable | Required | Default | Meaning |
|----------|----------|---------|---------|
| `PLATFORM` | yes | — | `td` (fixed by compose.yaml) |
| `KNOWLEDGE_API_URL` | yes | — | website base URL serving `/api/knowledge/manifest` |
| `KNOWLEDGE_API_KEY` | no | — | `nak_<platform>_…` key from the website. **Empty = anonymous bootstrap mode**: one pull per run (first install / manual checks), then idle — no automatic update cycle |
| `MANAGED_INFERENCE_URL` | no | — | empty: follow the dashboard's per-key *managed inference* toggle (on → the agent installs an OpenAI connection to the edge the website names, chat billed from prepaid credits; off → it removes it). `off`: never install it. A URL: use that edge address instead (testing) |
| `INFERENCE_CHECK_SECONDS` | no | `600` | how often the toggle is checked between the weekly knowledge cycles (min 60) |
| `QDRANT_URL` | no | `http://qdrant:6333` | local Qdrant admin REST |
| `OLLAMA_URL` | no | `http://ollama:11434` | local Ollama |
| `KNOWLEDGE_EMBEDDING_MODEL` | no | `nomic-embed-text` | must match the manifest |
| `KNOWLEDGE_GATEWAY_URL` | no | `http://knowledge-gateway:8001` | the knowledge gateway that serves `/v1/filters` (and the OWUI filter's valve target) |
| `OPENWEBUI_URL` | no | — | enables OWUI function auto-install |
| `OPENWEBUI_ADMIN_EMAIL` / `_PASSWORD` | no | — | OWUI admin credentials (local only) |
| `MANIFEST_VERIFY_KEY` | no | built-in platform key | Ed25519 public key(s), hex, comma-separated; overrides the built-in key. Signatures are always verified |
| `SYNC_INTERVAL_SECONDS` | no | `604800` | seconds between cycles (weekly by design) |
| `SYNC_JITTER_SECONDS` | no | `600` | random jitter added to interval |
| `RECOVER_MODE` | no | `agent` | `agent` = download + verify + upload (safest); `server` = Qdrant fetches the URL itself |
| `KNOWLEDGE_DOWNLOAD_HOSTS` | no | — | comma-separated allowlist of snapshot download hosts (HTTPS, no redirects or private targets either way) |
| `DASHBOARD_URL` | no | platform website | where the OWUI account banner links; empty hides the banner |
| `STATE_DIR` | no | `/data` | state file directory |
| `HEALTH_PORT` | no | `8080` | `/healthz` port (0 = off) |

## Manifest contract

See `src/knowledge_base_sync/manifest.py`. Publisher side (Ed25519 keypair, signing,
bucket upload) lives in the private infra repo.
