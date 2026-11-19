# ChopChat self-host

Run the ChopChat knowledge chat on your own hardware. The community knowledge
base (RAG) is **pulled** from our hosted version — you never run the indexing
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
                            RGB Club hosted infra ─────┘           │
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
3. **Connect a chat model** — the stack ships the knowledge, not a chat
   model. Pick one route (details in [Connect a chat model](#connect-a-chat-model)):
   - **Ollama / LM Studio on this machine** — Ollama at
     `localhost:11434` is already connected; its models show up in the model
     picker. LM Studio: add it under *Admin Settings → Connections*.
   - **A cloud provider with your own key** (OpenRouter, OpenAI, Anthropic …)
     — *Admin Settings → Connections*, values in the table below.
   - **Our models with prepaid credits** — turn on *managed inference* for
     your key in the dashboard (needs the account key from step 6).
4. **Wait for the first sync** — `docker compose logs -f knowledge-base-sync`. The first
   cycle downloads the full knowledge snapshot and may take a while depending
   on its size. The `knowledge-base-sync` health endpoint stays at `/healthz` inside the
   compose network. In the same cycle the agent installs the retrieval filter
   from the gateway (`docker compose logs knowledge-base-sync | grep "owui: filter"`).
5. **Ask a question** — pick your model in the chat's model picker and ask.
   The retrieval filter runs on every turn
   through the local gateway (hybrid search + rerank + the requery decision),
   and the "Contributors (N)" chip appears next to OWUI's own sources.
6. **(Optional) Automatic weekly updates** — register a free account at
   [chopchat.io](https://chopchat.io), open *Dashboard → self-host*, create a
   key (`nak_td_…`, see [docs/api-key.md](docs/api-key.md)) and paste it into
   `.env` as `KNOWLEDGE_API_KEY`, then `docker compose up -d` again. Without
   a key the agent checks for updates only when you restart it. Open WebUI
   always shows a dismissible **Your account** banner linking to your
   dashboard on chopchat.io — credits, attribution and your self-host key.

## Connect a chat model

The stack runs no chat model of its own. The bundled `ollama` container only
does **embeddings** (its vectors must match the snapshots) and is not offered
for chat. Which keys go where:

| Key | Where it goes |
|-----|---------------|
| `WEBUI_ADMIN_PASSWORD`, `WEBUI_SECRET_KEY` | `.env` (required) |
| `KNOWLEDGE_API_KEY` (`nak_td_…`, optional) | `.env` — weekly knowledge updates, and the credential for managed inference |
| Model provider keys (OpenAI, Anthropic, OpenRouter …) | Open WebUI → *Admin Settings → Connections* |
| `TYPESAFE_API_KEY` (optional) | `.env` — Jev reranking, see [docs/reranking.md](docs/reranking.md) |

**Your provider keys stay here.** A key you enter under *Connections* is
stored in this stack's database on your machine and never sent to
chopchat.io. The website's *ai keys* page belongs to the hosted chat and has
nothing to do with a self-hosted stack.

### Add a connection

*Admin Settings → Connections*, then **+** next to the connection type:

| Provider | Connection type | URL | Key |
|----------|-----------------|-----|-----|
| OpenRouter (many models, one key) | OpenAI API | `https://openrouter.ai/api/v1` | `sk-or-…` from openrouter.ai/keys |
| OpenAI | OpenAI API | `https://api.openai.com/v1` | `sk-…` from platform.openai.com |
| Anthropic (Claude) | **Anthropic** (native) | prefilled | `sk-ant-…` from console.anthropic.com |
| Any other OpenAI-compatible cloud (Groq, Mistral, Together …) | OpenAI API | the provider's `/v1` base URL | the provider's key |
| LM Studio on this machine | OpenAI API | `http://host.docker.internal:1234/v1` | leave empty |
| llama.cpp server / vLLM on this machine | OpenAI API | `http://host.docker.internal:<port>/v1` | leave empty (or the server's `--api-key`) |
| Ollama on this machine | Ollama API | `http://host.docker.internal:11434` | already set up — edit only for another host or port |

Save, and the provider's models appear in the chat's model picker. Providers
like OpenRouter list hundreds: limit them with the connection's *Model IDs*
field, or hide models under *Admin Settings → Models*. That page is also
where you set which users or groups see each model.

For Claude use the native **Anthropic** type, not the OpenAI-compatible one:
Anthropic's OpenAI-compat endpoint is evaluation-grade and drops prompt
caching (about 10x the input cost on long RAG conversations with your own
key). Native gives caching, thinking output and the full feature set.

**Keys in `.env` instead?** Open WebUI also reads `OPENAI_API_BASE_URLS` /
`OPENAI_API_KEYS` (and `OLLAMA_BASE_URL`) from `.env`, but **only on its first
start**. After that its database wins and editing `.env` changes nothing. Use
the UI unless you script fresh installs; `.env.example` has the format.

### Our models with prepaid credits

Turn on *managed inference* for your key in the dashboard. This needs
`KNOWLEDGE_API_KEY`: the same `nak_td_…` key is the credential. Within a few
minutes `knowledge-base-sync` adds the connection to our models next to any
you made yourself; turn the toggle off and it removes that connection again,
leaving yours alone. No `.env` change or restart. `MANAGED_INFERENCE_URL=off`
in `.env` keeps it out regardless of the toggle. In this mode your prompts go
to us and on to the model provider.

### Model servers on this machine

Model servers on the same machine are reachable as `host.docker.internal`.
This works on Docker Desktop and, through the stack's `extra_hosts` entry,
on Linux too. On Linux the server must also listen beyond loopback, or the
container can't reach it: start Ollama with `OLLAMA_HOST=0.0.0.0`, turn on
*Serve on Local Network* in LM Studio, and keep that port closed to your LAN
in the firewall. With no Ollama running, the preset Ollama connection simply
lists no models.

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
  [RGB-club/chopchat-wizard](https://github.com/RGB-club/chopchat-wizard)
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

The code in this repo (compose stack, `knowledge-base-sync` agent, scripts,
docs) is **MIT** — see [LICENSE](LICENSE).

Everything the stack pulls at runtime keeps its own licence:

- **`knowledge-gateway` and `rerank` images** are built from our Business
  Source License 1.1 code. Self-hosting is permitted, including commercial
  internal use; hosting or reselling them as a service to third parties for
  monetary compensation is not.
- **Knowledge snapshots** (the Knowledge Index: Qdrant collections, embeddings,
  source-derived fragments, metadata) are licensed under Part B of the
  [Self-Hosted Software and Knowledge Licence](https://chopchat.io/legal/self-hosted-licence).
  You may use them with your own self-hosted knowledge service, including
  commercially; you may not redistribute or commercialize the Index itself.
- **Open WebUI, Qdrant, Ollama, Postgres and Valkey** are third-party
  components under their own licences — see
  [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). The stack defaults to
  Open WebUI's stock identity; the optional brand skin
  (`branding/custom-brand.css.example`) and any `WEBUI_NAME` change require an
  enterprise licence/written permission above 50 end users in a rolling
  30-day period.
