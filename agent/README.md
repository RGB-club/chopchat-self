# kb-sync agent

Self-host side synchroniser: pulls signed Qdrant collection snapshots from the
knowledge API, installs them into the local Qdrant via atomic alias swaps,
keeps the Ollama embedding model pinned to the manifest, and keeps the OWUI
attribution filter current.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Tests are hermetic — fakes for Qdrant/Ollama/OWUI, real Ed25519 signing via
PyNaCl. No network, no Docker needed.

## Build & publish

Handled by `.github/workflows/publish-agent.yml` (tests → GHCR `v0.1` tag on
main, `latest` on releases). Manual build:

```bash
docker build -t ghcr.io/justrtfm-ai/kb-sync-chopchat:v0.1 .
```

## Configuration (environment)

| Variable | Required | Default | Meaning |
|----------|----------|---------|---------|
| `PLATFORM` | yes | — | `td` (fixed by compose.yaml) |
| `KNOWLEDGE_API_URL` | yes | — | website base URL serving `/api/knowledge/manifest` |
| `KNOWLEDGE_API_KEY` | yes | — | `nak_<platform>_…` key from the website |
| `QDRANT_URL` | no | `http://qdrant:6333` | local Qdrant admin REST |
| `OLLAMA_URL` | no | `http://ollama:11434` | local Ollama |
| `KNOWLEDGE_EMBEDDING_MODEL` | no | `nomic-embed-text` | must match the manifest |
| `OPENWEBUI_URL` | no | — | enables OWUI function auto-install |
| `OPENWEBUI_ADMIN_EMAIL` / `_PASSWORD` | no | — | OWUI admin credentials (local only) |
| `MANIFEST_VERIFY_KEY` | no | — | Ed25519 public key (hex); unset = warn-only |
| `SYNC_INTERVAL_SECONDS` | no | `604800` | seconds between cycles (weekly by design) |
| `SYNC_JITTER_SECONDS` | no | `600` | random jitter added to interval |
| `RECOVER_MODE` | no | `server` | `server` = Qdrant fetches from URL; `agent` = download + upload |
| `STATE_DIR` | no | `/data` | state file directory |
| `HEALTH_PORT` | no | `8080` | `/healthz` port (0 = off) |

## Manifest contract

See `src/kb_sync/manifest.py`. Publisher side (Ed25519 keypair, signing,
bucket upload) lives in the private infra repo.
