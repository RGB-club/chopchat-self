# ChopChat self-host

Run the ChopChat knowledge chat on your own hardware. The community knowledge
base (RAG) is **pulled** from our hosted version — you never run the scraping
or embedding pipeline yourself.

The whole system is **free** — the stack, the Qdrant snapshot updates, the
Wizard in your IDE. The **first knowledge download works without any account**:
`docker compose up -d` and the stack pulls the current snapshot anonymously.
Registration is only what makes the knowledge **update itself**: with a free
account key (`nak_td_…`) the knowledge-base-sync agent checks every week on its own.
It also meters the pulls and lets us rate-limit and revoke abuse — without a
key you re-check manually (restart the knowledge-base-sync container).

```
┌────────────────────────────────────────────────────────────────────┐
│  your machine (docker compose)                                     │
│                                                                    │
│  open-webui ◄── chat + RAG          knowledge-base-sync ──► pulls signed       │
│      │  ▲                           │            snapshots on a    │
│      ▼  │                           ▼            schedule          │
│   knowledge-gateway ◄── hybrid search,       knowledge API ──────┐ │
│      │  ▲              rerank, requery, chip │                   │ │
│      ▼  │                                    ▼                   │ │
│   qdrant      ollama (embedding)      rerank (local models)       │ │
└──────────────────────────────────────────────────────┼───────────┼─┘
                                                       │           │
                            justrtfm hosted infra ─────┘           │
              (Railway: Qdrant → publisher → storage bucket) ──────┘
```

**What runs locally:** `open-webui` (SQLite by default), `qdrant`, a small CPU
`ollama` (embedding only — query vectors must match the snapshot's vectors),
the **knowledge gateway** (the same image the hosted service runs: hybrid
retrieval + reranking + the requery decision + the Contributors chip) with its
local rerank service, and the `knowledge-base-sync` agent that downloads, verifies and
installs knowledge snapshots with zero downtime (atomic alias swap).

**What doesn't run locally:** scrapers, the RAG pipeline, the hosted
attribution/payout services. That's the point — and it's also why local reads
never pay anyone: attribution stays in the gateway's local database and the
Contributors chip is the only credit self-host produces.

## Quickstart

1. **Set up the stack**
   ```bash
   cp .env.example .env
   # edit .env — two values, nothing else:
   #   WEBUI_ADMIN_PASSWORD  your OWUI admin password (WEBUI_ADMIN_EMAIL is the login)
   #   WEBUI_SECRET_KEY      python -c "import secrets; print(secrets.token_hex(32))"
   docker compose up -d
   ```
   No account needed for the first pull — the stack bootstraps the knowledge
   base anonymously. The knowledge gateway and rerank service start with the
   stack: retrieval already runs through them, exactly like the hosted chat.
2. **Sign in** — open http://localhost:3100 with `WEBUI_ADMIN_EMAIL` /
   `WEBUI_ADMIN_PASSWORD`. Open WebUI creates that admin on first start, and
   knowledge-base-sync uses the same login to install the retrieval filter (and the
   platform skills) — that is why the password lives in `.env`. Signups stay
   disabled.
3. **Wait for the first sync** — `docker compose logs -f knowledge-base-sync`. The first
   cycle downloads the full knowledge snapshot and may take a while depending
   on its size. The `knowledge-base-sync` health endpoint stays at `/healthz` inside the
   compose network. In the same cycle the agent installs the retrieval filter
   from the gateway (`docker compose logs knowledge-base-sync | grep "owui: filter"`).
4. **Ask a question** — just chat. The retrieval filter runs on every turn
   through the local gateway (hybrid search + rerank + the requery decision),
   and the "Contributors (N)" chip appears next to OWUI's own sources.
5. **(Optional) Automatic weekly updates** — register a free account at
   [chopchat.io](https://chopchat.io), open *Dashboard → self-host*, create a
   key (`nak_td_…`, see [docs/api-key.md](docs/api-key.md)) and paste it into
   `.env` as `KNOWLEDGE_API_KEY`, then `docker compose up -d` again. Without
   a key the agent checks for updates only when you restart it. Open WebUI
   always shows a dismissible **Your account** banner linking to your
   dashboard on chopchat.io — credits, attribution and your self-host key.

## Use your own models

The `ollama` container only does **embeddings** — its vectors must match the
snapshots, keep it as the RAG embedding engine. Chat models are whatever you
connect in OWUI: Admin Settings → Connections takes any OpenAI-compatible
endpoint (LM Studio, llama.cpp server, vLLM, cloud providers) plus an Ollama
connection for models on your own machine.

**Your provider keys stay here.** A key for OpenAI, Anthropic, OpenRouter or
any other provider is entered in this stack's Open WebUI (Admin Settings →
Connections) and stored in its database on your machine. It is never sent
to chopchat.io; the website's *ai keys* page belongs to the hosted chat and has
nothing to do with a self-hosted stack.

**Or use our models with prepaid credits.** Set `MANAGED_INFERENCE_URL` in
`.env` and turn on *managed inference* for your key in the dashboard
(`.env.example` has the details). `knowledge-base-sync` adds the connection;
remove the variable and run `docker compose up -d` and it removes the
connection again, leaving the ones you made yourself alone. In this mode
your prompts go to us and on to the model provider.

Model servers on the same machine are reachable as `host.docker.internal` —
e.g. `http://host.docker.internal:11434` for Ollama,
`http://host.docker.internal:1234/v1` for LM Studio. This works on Docker
Desktop and, through the stack's `extra_hosts` entry, on Linux too. On Linux
the server must also listen beyond loopback, or the container can't reach it:
start Ollama with `OLLAMA_HOST=0.0.0.0`, turn on *Serve on Local Network* in
LM Studio, and keep that port closed to your LAN in the firewall.

**GPU.** Local chat models use the GPU through whatever serves them (Ollama,
LM Studio …), so this stack needs nothing extra for that. Open WebUI's `-cuda`
image (`OPENWEBUI_VERSION=v0.13.3-cuda` in `.env`) only speeds up Open WebUI's
own voice input (Whisper speech-to-text). Embeddings and reranking run in
other containers either way. The image is several GB larger and needs an
NVIDIA GPU with the NVIDIA Container Toolkit (Linux/WSL), plus a
`compose.override.yaml` that hands the GPU to Open WebUI:

```yaml
services:
  open-webui:
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: [gpu]
```

Keep the `-cuda` suffix when you move to a new release's pin. Don't use the
`-ollama` image: this stack already runs its own Ollama.

For Claude use OWUI's native **Anthropic** connection type, not the
OpenAI-compatible one: Anthropic's OpenAI-compat endpoint is evaluation-grade
and drops prompt caching (about 10x the input cost on long RAG conversations
with your own key). Native gives caching, thinking output and the full feature
set.

Not running this stack at all? Pair any local model with the hosted knowledge
base instead: from your IDE via the **ChopChat Wizard** MCP
(`https://knowledge.chopchat.io/mcp` + your `nak_td_…` key — see below), or in
the hosted chat at [chopchat.io](https://chopchat.io). Local weights + hosted
knowledge is a supported mode on every route.

## The TouchDesigner plugin

The [ChopChat plugin](../client) works against this stack: create
`chopchat/.env` in TouchDesigner's preferences folder
(`print(app.preferencesFolder)`) with `OWUI_URL=http://localhost:3100` and the
plugin loads your chat. Two of its three PC switches work fully self-hosted:

- **Files** — the chat in this window reads and edits your project files
  through the agent's own face on `127.0.0.1:7131`.
- **Claude** — your own signed-in Claude Code as the chat's model ("Claude ·
  this PC").

**Remote** — reaching this PC from your phone or another device — is
**hosted-only** and stays hidden in the plugin here. It links a PC through our
account website (`/api/remote/devices`) and connects out to our relay; both are
part of the hosted service. A Tailscale or Cloudflare tunnel is *not* a
substitute for it: the relay speaks its own frame protocol and resolves the
user through the website, which a plain HTTP tunnel does not provide.

Want the same reach self-hosted? Use Open WebUI's own connections instead:
expose this machine with a tunnel and add it in Open WebUI as an **admin Open
Terminal connection** (files and a terminal) or an **MCP connection** (your
editor tools) at the tunnel URL. Why the hosted product builds on a relay
instead is in `remote-relay-design.md` §3.

## Documentation

| Doc | Contents |
|-----|----------|
| [docs/api-key.md](docs/api-key.md) | API keys, rate limits, revocation |
| [docs/telemetry.md](docs/telemetry.md) | Attribution opt-in/out (telemetry is off by default) |
| [docs/studio-scaling.md](docs/studio-scaling.md) | Postgres/Redis profile, multi-instance, SQLite→Postgres upgrade |
| [docs/upgrades.md](docs/upgrades.md) | How updates arrive, version pins, compatibility, rollback |
| [docs/reranking.md](docs/reranking.md) | Reranking and the search decision: local (default) vs Jev with your own key |
| [docs/theme.md](docs/theme.md) | Chat colors, using your own stylesheet |
| [agent/](agent/) | knowledge-base-sync agent source, tests, image build |

## Updates

Nothing here updates itself except **knowledge data** (weekly, signed,
atomic). The stack changes only when *you* change it:

```bash
git pull --ff-only
./scripts/upgrade.sh      # preflight → pull → up -d → post-checks
```

Current release **v0.4.0** — tested against Open WebUI **v0.13.3** (expected
range `v0.13.x`), knowledge-gateway `v0.1.x`, knowledge-base-sync `v0.3.3`. Image pins
live in `.env` and are bumped by release; Open WebUI in particular is pinned,
never `:latest`. Setting `OPENWEBUI_VERSION` to a newer tag opts ahead of the
tested stack (you're the tester then). The published snapshots can carry
stack floors (`min_stack_version` / `min_gateway_version`): an outdated stack
refuses *new* snapshots with an actionable log line instead of applying
something it can't use — its current snapshot keeps serving.

Full details, the compatibility matrix and rollback:
[docs/upgrades.md](docs/upgrades.md).

## ChopChat Wizard — knowledge in your IDE

The **ChopChat Wizard** gives IDE agents (VS Code, Claude Code, Cursor, …) the
same community knowledge the chat uses — as a slim, knowledge-only MCP.
Deliberately **no patch-editing tooling**: it composes with any other MCP
(such as editor MCPs) or works on its own, and never pretends to be a full
editor assistant.

- **Hosted (default)** — point your MCP client at
  `https://knowledge.chopchat.io/mcp` (Streamable HTTP) and authenticate with
  your `nak_td_…` API key (free account required; metered — see
  [docs/api-key.md](docs/api-key.md)).
- **Installable stdio client** — for clients without remote-MCP support:
  [justrtfm-ai/chopchat-wizard](https://github.com/justrtfm-ai/chopchat-wizard)
  (`uvx chopchat-wizard` with your `nak_td_…` key in `CHOPCHAT_API_KEY`) —
  same key, same account. For a local stack set
  `CHOPCHAT_GATEWAY_URL=http://127.0.0.1:8001` and pass `--local` with no key:
  the gateway is open while it has no API keys.
- **Self-hosted** — the gateway is part of the default stack, so
  `http://127.0.0.1:8001/mcp` is already there. It serves the snapshots your
  `knowledge-base-sync` agent pulled: no hosted access at query time, and nothing metered
  (a self-host stack has no website bridge). Stop the service and set
  `KNOWLEDGE_RERANK_PROVIDER=none` if you need a smaller footprint.

Either way the tool is one thing: `search_community_knowledge` — semantic
search with source metadata and community attribution.

## What the sync agent does

On start and then once per interval (default: weekly — registered mode only):

1. Fetches the **signed manifest** (version, sha256, embedding model) from the
   knowledge API — anonymously in bootstrap mode, with your key in registered
   mode. The Ed25519 signature is always verified, with the platform key
   built into knowledge-base-sync — nothing to configure.
2. If there is a new version: restores the snapshot into a *new* physical
   Qdrant collection, then atomically re-points the alias
   (e.g. `td_knowledge` → `td_knowledge_v2026-09-06…`). Your chat keeps
   serving the previous snapshot during the swap.
3. Prunes superseded snapshot collections. Never touches collections outside
   the platform prefix — OWUI's own uploads stay yours.
4. Pulls the pinned embedding model into local Ollama if missing (also done
   once by the stack itself, via the `ollama-init` one-shot service), and
   refuses snapshots built with a different model than
   `KNOWLEDGE_EMBEDDING_MODEL`.
5. Installs/updates the retrieval filter in OWUI via the admin API (needs
   `WEBUI_ADMIN_EMAIL`/`WEBUI_ADMIN_PASSWORD` in `.env`; otherwise install the
   filter manually from the gateway: `curl http://127.0.0.1:8001/v1/filters/td_knowledge_attribution`).
   The filter is **fetched from the knowledge gateway**, so it is always the
   exact version the gateway was built against, and the agent points the
   filter's `KNOWLEDGE_GATEWAY_URL` valve at the local gateway.

In **bootstrap mode** (no key in `.env`) the agent stops after one successful
pull and idles — `docker compose restart knowledge-base-sync` re-checks for a new
snapshot. In **registered mode** it keeps checking on the weekly interval.

Failure behaviour: if the API is unreachable, the key expired, or a download
fails, your stack **keeps working** on the last applied snapshot and retries
with backoff.

## Verifying the images

The three images the stack pulls are built and signed by GitHub Actions
(keyless Sigstore). To check a signature, or to pin an image by digest so a
moved tag can't change what you run, see
[docs/verify-images.md](docs/verify-images.md).

## License

MIT for everything in this repo. The knowledge snapshots are licensed for
personal use through the stack's pull mechanism — anonymous for the first
bootstrap, registered (free) for automatic updates — under the API terms, see
[docs/api-key.md](docs/api-key.md).
