# ChopChat self-host

**ChopChat is a TouchDesigner chat assistant backed by a community knowledge
base**: forum threads, the official docs and chat history, searchable by the
model on every question. This repository runs the whole chat on your own
machine with Docker: the chat interface, the search and the knowledge base.

- **Free.** No account is needed to install it and download the knowledge.
- **Private.** Your questions and your model keys stay on your machine.
- **Bring your own model.** The stack ships the knowledge, not a chat model.
  Use Ollama or LM Studio locally, a cloud provider with your own key, or our
  models with prepaid credits.

You never run the scraping or indexing yourself: the knowledge base arrives
as a signed, ready-made snapshot from chopchat.io and is swapped in without
downtime when a new one is published.

Contents: [Requirements](#requirements) ·
[Quickstart](#quickstart) · [Check that it works](#check-that-it-works) ·
[Connect a chat model](#connect-a-chat-model) ·
[Use it from TouchDesigner or your IDE](#use-it-from-touchdesigner-or-your-ide) ·
[Updates](#updates) · [Troubleshooting](#troubleshooting) ·
[How it works](#how-it-works) · [Documentation](#documentation) ·
[License](#license)

## Requirements

| | |
|---|---|
| Docker | Docker Desktop (Windows, macOS) or Docker Engine (Linux) with **Compose v2.24 or newer** (`docker compose version`) |
| Disk | about **15 GB** free: images 10 GB, knowledge 1 GB (twice that briefly during an update), models 0.4 GB |
| Memory | **4 GB** RAM available to Docker (the stack idles at about 2 GB), plus whatever a local chat model needs |
| CPU | any x86-64 or ARM64; no GPU needed |
| Ports | `3100` (chat) and `8001` (knowledge gateway), both on `127.0.0.1` only |
| Network | outbound HTTPS to `ghcr.io`, Docker Hub, `ollama.com`, `huggingface.co` and `chopchat.io` on first start |

`scripts/upgrade.sh` is a bash script: on Windows run it from Git Bash or WSL.

## Quickstart

```bash
git clone https://github.com/RGB-club/chopchat-self.git
cd chopchat-self
cp .env.example .env
```

Open `.env` and set two values:

| Variable | Value |
|---|---|
| `WEBUI_ADMIN_PASSWORD` | a password for the chat's admin account (the login is `WEBUI_ADMIN_EMAIL`, `admin@example.com` unless you change it) |
| `WEBUI_SECRET_KEY` | a long random string, e.g. `python -c "import secrets; print(secrets.token_hex(32))"` or `openssl rand -hex 32` |

Then start the stack:

```bash
docker compose up -d
```

The first start downloads the images, the embedding model and the knowledge
snapshot. Depending on your connection that takes 5–20 minutes. Follow it with:

```bash
docker compose logs -f knowledge-base-sync
```

When the log says the snapshot is applied and the filter is installed, open
**http://localhost:3100** and sign in with `WEBUI_ADMIN_EMAIL` /
`WEBUI_ADMIN_PASSWORD`. Sign-ups are disabled; add more users under
*Admin Panel → Users*.

Last step: [connect a chat model](#connect-a-chat-model). Until you do, the
model picker is empty (unless Ollama already runs on this machine).

## Check that it works

```bash
docker compose ps
```

All services should be `running` (or `healthy`), and `ollama-init` should have
exited with code 0.

```bash
docker compose logs knowledge-base-sync | grep -E "applied|owui: filter"
```

should show the applied snapshot version and the installed retrieval filter.
Then ask a TouchDesigner question in the chat. Under the answer you'll see
Open WebUI's sources and a **Contributors (N)** chip: that is the community
knowledge at work.

Something missing? See [Troubleshooting](#troubleshooting).

## Connect a chat model

Pick one route. You can add several; each model shows up in the chat's model
picker.

### Ollama or LM Studio on this machine

- **Ollama** at `localhost:11434` is connected already; its models appear in
  the picker by themselves.
- **LM Studio**: *Admin Settings → Connections → OpenAI API → +*, URL
  `http://host.docker.internal:1234/v1`, key empty.

On **Linux** the model server must listen beyond loopback or the container
can't reach it: start Ollama with `OLLAMA_HOST=0.0.0.0`, turn on *Serve on
Local Network* in LM Studio, and keep that port closed to your LAN in the
firewall.

The bundled `ollama` container is **not** for chat: it only computes
embeddings, which must match the snapshot.

### A cloud provider with your own key

*Admin Settings → Connections*, then **+** next to the connection type:

| Provider | Connection type | URL | Key |
|----------|-----------------|-----|-----|
| OpenRouter (many models, one key) | OpenAI API | `https://openrouter.ai/api/v1` | `sk-or-…` |
| OpenAI | OpenAI API | `https://api.openai.com/v1` | `sk-…` |
| Anthropic (Claude) | **Anthropic** (native) | prefilled | `sk-ant-…` |
| Other OpenAI-compatible clouds (Groq, Mistral, Together …) | OpenAI API | the provider's `/v1` base URL | the provider's key |
| llama.cpp server / vLLM on this machine | OpenAI API | `http://host.docker.internal:<port>/v1` | empty, or the server's `--api-key` |

For Claude use the native **Anthropic** type: Anthropic's OpenAI-compatible
endpoint drops prompt caching, which costs about 10x the input tokens on long
conversations.

Keys you enter here are stored in this stack's database and never sent to
chopchat.io. Providers that list hundreds of models (OpenRouter) can be
narrowed with the connection's *Model IDs* field or under *Admin Settings →
Models*, which also controls which users see which model.

### Our models, paid from prepaid credits

Needs a free account key, see [Automatic knowledge updates](#automatic-knowledge-updates).
Turn on *managed inference* for your key in the dashboard on chopchat.io.
Within ten minutes the stack adds a connection to our models next to yours;
turn it off and the connection is removed again. In this mode your prompts go
to us and on to the model provider. `MANAGED_INFERENCE_URL=off` in `.env`
keeps the connection out whatever the dashboard says.

## Use it from TouchDesigner or your IDE

### The ChopChat plugin

Download the plugin from [chopchat.io/downloads](https://chopchat.io/downloads).
To point it at this stack instead of the hosted chat, put a `.env` file with

```env
OWUI_URL=http://localhost:3100
```

next to `ChopChat.tox`, or in `chopchat/.env` inside TouchDesigner's
preferences folder (`print(app.preferencesFolder)` in the Textport). In the
plugin, **Files** (the chat reads and edits your project) and **Claude**
(your own signed-in Claude Code as the model) work fully self-hosted.
**Remote** (reaching this PC from your phone) needs the hosted relay and is
hidden here. If you need it on your own server, Open WebUI's **Tether**
desktop app connects a computer to your Open WebUI from any device; note that
Tether is under the Open WebUI Enterprise License, so commercial use needs a
licence from Open WebUI.

The plugin's tools, Files and Claude reach this chat from the page itself
(Open WebUI's per-user connections). Open WebUI **0.13.4 removed those**, so
keep `OPENWEBUI_VERSION` at the tested pin (see
[docs/upgrades.md](docs/upgrades.md)) until a stack release says otherwise.

### The Wizard: knowledge in your IDE

The knowledge gateway in this stack is also an MCP server for IDE agents (VS
Code, Claude Code, Cursor …). It offers one tool,
`search_community_knowledge`, over the snapshot you downloaded. Nothing is
metered and no key is needed:

```
http://127.0.0.1:8001/mcp      (Streamable HTTP)
```

For clients without remote-MCP support use the stdio client
[chopchat-wizard](https://github.com/RGB-club/chopchat-wizard) with
`CHOPCHAT_GATEWAY_URL=http://127.0.0.1:8001` and `--local`.

## Updates

**Knowledge** updates on its own once you add a free key (below). The
**stack** itself never changes unless you update it:

```bash
git pull --ff-only
./scripts/upgrade.sh      # backup → pull images → restart → health checks
```

Details, version pins and rollback: [docs/upgrades.md](docs/upgrades.md).

### Automatic knowledge updates

Without a key the stack downloads the knowledge once and then waits:
`docker compose restart knowledge-base-sync` checks for a newer snapshot. For
weekly updates on their own:

1. Register a free account at [chopchat.io](https://chopchat.io).
2. *Dashboard → self-host → create key* and copy the `nak_td_…` key (it is
   shown once).
3. Paste it into `.env` as `KNOWLEDGE_API_KEY` and run `docker compose up -d`.

The key is also what enables managed inference. Limits and revocation:
[docs/api-key.md](docs/api-key.md).

Open WebUI shows a dismissible **Your account** banner linking to your
dashboard on chopchat.io. Set `DASHBOARD_URL=` (empty) in `.env` to hide it.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `docker compose up` fails with `set KNOWLEDGE_API_URL in .env` | `.env` is missing or incomplete: `cp .env.example .env` and set the two values |
| `env_file` / `required` error from compose | Compose is older than v2.24: update Docker |
| No **Contributors** chip, answers ignore the forum | the filter isn't installed: check `WEBUI_ADMIN_PASSWORD` in `.env`, then `docker compose logs knowledge-base-sync \| grep owui`. It must match the admin password **at first start**; changing it later in `.env` doesn't change it in Open WebUI |
| Model picker is empty | no chat model connected yet, see [Connect a chat model](#connect-a-chat-model) |
| Local Ollama/LM Studio models don't appear (Linux) | the server listens on loopback only, see [Ollama or LM Studio](#ollama-or-lm-studio-on-this-machine) |
| `429` in the sync log | the anonymous download limit (per IP per week) is used up: wait, or add a free key |
| `ollama-init` exited with an error | the embedding model couldn't be downloaded (network/proxy): `docker compose up -d` retries |
| Not enough memory, slow answers | set `KNOWLEDGE_RERANK_PROVIDER=none` in `.env` and `docker compose stop rerank` ([docs/reranking.md](docs/reranking.md)) |

Your knowledge and chats survive restarts and upgrades: they live in Docker
volumes. `docker compose down -v` deletes them.

## How it works

```
 your machine ─────────────────────────────────────────────────────────────
                                                                           
   browser ──► open-webui ──► knowledge-gateway ──► qdrant  (knowledge)     
               (chat UI)      search + rerank   ──► rerank  (local model)   
                                                ──► ollama  (embeddings)    
                                                                           
   knowledge-base-sync ──► downloads signed snapshots into qdrant,          
                           installs the retrieval filter in open-webui      
 ──────────────────────────────────┬────────────────────────────────────────
                                   ▼                                        
                     chopchat.io (manifest) + snapshot storage              
```

| Service | Job |
|---|---|
| `open-webui` | the chat interface ([Open WebUI](https://github.com/open-webui/open-webui)); SQLite by default |
| `knowledge-gateway` | hybrid search, reranking, the "search again?" decision on follow-ups, the Contributors chip, the MCP endpoint. The same image the hosted chat runs |
| `rerank` | local cross-encoder that orders search results (CPU) |
| `qdrant` | vector database holding the knowledge snapshot (and your own uploads) |
| `ollama` | computes embeddings for search queries; must match the snapshot's model |
| `knowledge-base-sync` | downloads, verifies and installs snapshots; keeps the retrieval filter and the embedding model current |

What runs elsewhere: the scrapers, the indexing pipeline and the hosted
contributor payouts. Nothing about your questions leaves your machine; the
only outbound traffic is the snapshot download (plus your chosen model
provider, if it's a cloud one).

### The sync agent

On start, and weekly when a key is set, `knowledge-base-sync`:

1. fetches the manifest from chopchat.io and checks its Ed25519 signature
   against the key built into the agent;
2. restores a new snapshot into a **new** Qdrant collection, then atomically
   re-points the `td_knowledge` alias to it. The chat keeps serving the old
   one during the swap;
3. deletes superseded knowledge collections (never your own uploads);
4. refuses snapshots built with a different embedding model than
   `KNOWLEDGE_EMBEDDING_MODEL`;
5. installs or updates the retrieval filter in Open WebUI, fetched from the
   local gateway so the two always match.

If chopchat.io is unreachable, a key expires or a download fails, the stack
keeps running on the last snapshot and retries with backoff.

## Documentation

| Doc | Contents |
|-----|----------|
| [docs/upgrades.md](docs/upgrades.md) | updates, version pins, compatibility matrix, rollback |
| [docs/api-key.md](docs/api-key.md) | the free account key, rate limits, revocation |
| [docs/reranking.md](docs/reranking.md) | reranking and the search decision: local (default), Jev with your own key, or off |
| [docs/studio-scaling.md](docs/studio-scaling.md) | Postgres + Valkey profile, several Open WebUI instances, exposing it to the internet |
| [docs/theme.md](docs/theme.md) | chat colours, your own stylesheet |
| [docs/telemetry.md](docs/telemetry.md) | what stays local, why self-host reads pay no one |
| [docs/verify-images.md](docs/verify-images.md) | checking image signatures, pinning by digest |
| [CHANGELOG.md](CHANGELOG.md) | release notes |
| [agent/](agent/) | the sync agent's source and tests |

**GPU for voice input.** Open WebUI's `-cuda` image (`OPENWEBUI_VERSION=v0.13.3-cuda`)
only speeds up its own speech-to-text; chat models use the GPU through
whatever serves them. It needs an NVIDIA GPU, the NVIDIA Container Toolkit and
a `compose.override.yaml`:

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

Don't use the `-ollama` image: this stack runs its own Ollama.

## License

The code in this repository (compose stack, `knowledge-base-sync`, scripts,
docs) is **MIT**, see [LICENSE](LICENSE). What the stack downloads keeps its
own licence:

- **`knowledge-gateway` and `rerank` images**: Business Source License 1.1.
  Self-hosting is permitted, including commercial internal use; offering them
  as a paid service to third parties is not.
- **Knowledge snapshots**: Part B of the
  [Self-Hosted Software and Knowledge Licence](https://chopchat.io/legal/self-hosted-licence).
  Use them with your own self-hosted stack, commercially too; don't
  redistribute or sell the index itself.
- **Open WebUI, Qdrant, Ollama, Postgres, Valkey**: their own licences, see
  [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). Changing `WEBUI_NAME` or
  applying the optional brand skin counts as rebranding Open WebUI, which
  above 50 end users in 30 days needs an enterprise licence or written
  permission ([docs/theme.md](docs/theme.md)).
