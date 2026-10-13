# ChopChat self-host

Run the ChopChat knowledge chat on your own hardware. The community knowledge
base (RAG) is **pulled** from our hosted version on a schedule — you never run
the scraping or embedding pipeline yourself.

The whole system is **free** — the stack, the Qdrant snapshot updates, the
Wizard in your IDE. The only requirement is a (free) registered account: your
API key (`nak_td_…`) meters the snapshot pulls and unlocks the hosted
Wizard. This keeps the redistribution inside our terms and lets us rate-limit
and revoke abuse.

```
┌────────────────────────────────────────────────────────────────────┐
│  your machine (docker compose)                                     │
│                                                                    │
│  open-webui ◄── chat + RAG          kb-sync ──► pulls signed       │
│      │  ▲                           │            snapshots on a    │
│      ▼  │                           ▼            schedule          │
│   qdrant      ollama (embedding)  knowledge API ──────┐            │
└───────────────────────────────────────────────────────┼────────────┘
                                                        │
                             justrtfm hosted infra ─────┘
                      (Railway: Qdrant → publisher → storage bucket)
```

**What runs locally:** `open-webui` (SQLite by default), `qdrant`, a small CPU
`ollama` (embedding only — query vectors must match the snapshot's vectors),
and the `kb-sync` agent that downloads, verifies and installs new knowledge
snapshots with zero downtime (atomic alias swap).

**What doesn't run locally:** scrapers, the RAG pipeline, attribution
services. That's the point.

## Quickstart

1. **Get an API key** — register a free account at
   [chopchat.ai](https://chopchat.ai), open *Dashboard → self-host* and create
   a key (`nak_td_…`). See [docs/api-key.md](docs/api-key.md).
2. **Set up the stack**
   ```bash
   cp .env.example .env
   # edit .env: paste your KNOWLEDGE_API_KEY, set WEBUI_SECRET_KEY
   docker compose up -d
   ```
3. **Create the OWUI admin account** — open http://localhost:3100 and create
   the admin account. Signups are disabled after that.
4. **Wait for the first sync** — `docker compose logs -f kb-sync`. The first
   cycle downloads the full knowledge snapshot and may take a while depending
   on its size. The `kb-sync` health endpoint stays at `/healthz` inside the
   compose network.
5. **Ask a question** — in OWUI, attach the knowledge collection and chat.
   The "Contributors (N)" chip appears next to OWUI's own sources.

## Use your own models

The `ollama` container only does **embeddings** — its vectors must match the
snapshots, keep it as the RAG embedding engine. Chat models are whatever you
connect in OWUI: Admin Settings → Connections takes any OpenAI-compatible
endpoint (LM Studio, llama.cpp server, vLLM, cloud providers) plus an Ollama
connection for models on your own machine (e.g. `host.docker.internal:11434`).

Not running this stack at all? Pair any local model with the hosted knowledge
base instead: from your IDE via the **ChopChat Wizard** MCP
(`https://chopchat.ai/mcp` + your `nak_td_…` key — see below), or in the
hosted chat at [chopchat.ai](https://chopchat.ai). Local weights + hosted
knowledge is a supported mode on every route.

## Documentation

| Doc | Contents |
|-----|----------|
| [docs/api-key.md](docs/api-key.md) | API keys, rate limits, revocation |
| [docs/telemetry.md](docs/telemetry.md) | Attribution opt-in/out (telemetry is off by default) |
| [docs/studio-scaling.md](docs/studio-scaling.md) | Postgres/Redis profile, multi-instance, SQLite→Postgres upgrade |
| [agent/](agent/) | kb-sync agent source, tests, image build |

## ChopChat Wizard — knowledge in your IDE

The **ChopChat Wizard** gives IDE agents (VS Code, Claude Code, Cursor, …) the
same community knowledge the chat uses — as a slim, knowledge-only MCP.
Deliberately **no patch-editing tooling**: it composes with any other MCP
(such as editor MCPs) or works on its own, and never pretends to be a full
editor assistant.

- **Hosted (default)** — point your MCP client at
  `https://chopchat.ai/mcp` (Streamable HTTP) and authenticate with your
  `nak_td_…` API key (free account required; metered per key).
  See [docs/api-key.md](docs/api-key.md).
- **Installable stdio client** — for clients without remote-MCP support:
  [justrtfm-ai/chopchat-wizard](https://github.com/justrtfm-ai/chopchat-wizard)
  (`uvx chopchat-wizard` with your `nak_td_…` key in `CHOPCHAT_API_KEY`) —
  same key, same account.
- **Self-hosted (optional profile)** —
  `docker compose --profile wizard up -d` adds the wizard service against your
  local Qdrant: `http://localhost:8001/mcp`. It serves the snapshots your
  `kb-sync` agent already pulled with your key — no hosted access at query
  time, and locally it stays open while no API keys exist
  (see the `WIZARD_*` entries in `.env.example`).

Either way the tool is one thing: `search_community_knowledge` — semantic
search with source metadata and community attribution.

## What the sync agent does

On start and then once per interval (default: weekly):

1. Fetches the **signed manifest** (version, sha256, embedding model) from the
   knowledge API with your key. Signature verified with Ed25519 when
   `MANIFEST_VERIFY_KEY` is set in `.env`.
2. If there is a new version: restores the snapshot into a *new* physical
   Qdrant collection, then atomically re-points the alias
   (e.g. `td_knowledge` → `td_knowledge_v2026-09-06…`). Your chat keeps
   serving the previous snapshot during the swap.
3. Prunes superseded snapshot collections. Never touches collections outside
   the platform prefix — OWUI's own uploads stay yours.
4. Pulls the pinned embedding model into local Ollama if missing, and refuses
   snapshots built with a different model than `KNOWLEDGE_EMBEDDING_MODEL`.
5. Installs/updates the attribution filter in OWUI via the admin API (needs
   `WEBUI_ADMIN_EMAIL`/`WEBUI_ADMIN_PASSWORD` in `.env`; otherwise install the
   filter manually from `agent/src/kb_sync/filters/`).

Failure behaviour: if the API is unreachable, the key expired, or a download
fails, your stack **keeps working** on the last applied snapshot and retries
with backoff.

## License

MIT for everything in this repo. The knowledge snapshots are licensed for use
by registered accounts under the API terms — see
[docs/api-key.md](docs/api-key.md).
