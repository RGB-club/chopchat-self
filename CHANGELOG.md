# Changelog

All notable changes to the ChopChat self-host stack. The stack never
auto-updates: **`git pull` + `./scripts/upgrade.sh`** applies a release (see
[docs/upgrades.md](docs/upgrades.md)). Knowledge *data* is separate — it
updates weekly by itself (signed snapshots, atomic alias swap) and never
requires a stack release.

Image pins live in `compose.yaml` (overridable in `.env`); `.env.example`
always matches the current release — after an update, diff your `.env`
against it for new options.

## [0.5.0] — UNRELEASED

The chat and search work the hosted chat got since 9 December: a new model picker, EU
models, faster knowledge searches (Open WebUI `chopchat-owui:v0.13.5-3`, relay
`v0.1.4`, gateway and rerank `v0.3.8`, knowledge-base-sync `v0.3.12`).

### Added

- **A model picker with sections and short names.** With managed inference, our models
  are under *Credits*, *Open* and *EU*, models on your computers under *This PC*,
  *My PC* and *Team PC*, and models of your own connections under *This server*. Model
  ids stay the same, so chats, presets and defaults keep working.
- **EU models with managed inference:** DeepSeek V4.1 Flash, GLM 5.3 Flash, Qwen4 35B
  and Kimi K3.1 Pro run on hosts in the EU, at list price from the same credits.
- **Another reranker with your own key:** `pplx_decider`, Perplexity's open decision
  model at an EU host. Off by default; see [docs/reranking.md](docs/reranking.md).

### Changed

- **Messages that ask the assistant to do or look at something skip the knowledge
  search** ("run git status", "which project is open?"), so those answers start sooner.
  Questions that need know-how still search. The decision is made on your server.
- Knowledge searches are faster: the official docs are searched beside the forum
  instead of after it.
- The MCP servers of a chat connect side by side, not one after the other.
- The wizard tells your IDE's agent to name the forum threads and docs it used.
- Voice recordings are deleted as soon as they are transcribed. Stock Open WebUI keeps
  them.

### Fixed

- **Stop ends the model's answer at once.** Before, the model could go on writing, and
  costing, for up to 30 seconds.
- "Model not found" in the middle of an answer that uses tools, when a connection was
  saved meanwhile.
- Remote: a short connection drop on the PC no longer ends in an error right away,
  finished answers no longer look busy for up to 10 seconds, and a coding agent works
  again after many runs in a row.

## [0.4.9] — 2026-12-23

The knowledge search fixes the hosted chat got since 1 December (gateway and rerank
`v0.3.7`, retrieval filter `1.11.8`).

### Fixed

- **Fewer answers without community knowledge.** The minimum score could drop every
  excerpt for a long or detailed question; the best matches are now kept, and long
  messages are scored sentence by sentence.
- Knowledge searches get 25 seconds instead of 15 before the chat answers without them.
- Pasted code and logs are no longer split into several searches, and a short new
  question no longer brings up the topic of the previous one.
- Local models get a smaller prompt, which leaves more of their context for the chat.
- Long chats with our models (managed inference) cost less: the provider's prompt cache
  now survives from turn to turn.
- Messages that need no knowledge search say so in the status line, and a question whose
  language is unclear is answered in English.

### Changed

- The rerank image contains its model (MiniLM, about 90 MB), so a first start no longer
  downloads it from Hugging Face.
- Jev with your own key: version `1.16.0`, with the search decision's threshold
  calibrated for it. A `REQUERY_SKIP_THRESHOLD` in your `.env` still wins.

### Security

- Rerank image: updated `transformers` and `filelock` (published advisories).

### Docs

- README: which model writes chat titles and follow-up questions, and how to change it.

## [0.4.8] — 2026-12-23

A security release: update if anyone but you can reach your Open WebUI.

### Security

- **Open WebUI no longer uses the `orjson` library to read requests and write
  responses** (`ENABLE_ORJSON: "False"` in `compose.yaml`). `orjson` has open security
  advisories, one of them critical (GHSA-x24x-6cph-g679), and no fixed release yet.
  Open WebUI uses Python's own JSON module instead; chats and settings stay as they
  are. We will switch it back on once a fixed version is out.

### Changed

- knowledge-base-sync `v0.3.11` no longer keeps the old 15-second limit for knowledge
  searches that Open WebUI had stored as a setting, so the next gateway release can
  raise it. Nothing changes until then, and a limit you set yourself stays.

## [0.4.7] — 2026-12-09

Update before (or together with) the TouchDesigner plugin **0.7.1**: with 0.7.1 and
an older stack, the chat window's model can read files on This PC but not change
them.

### Fixed

- **The chat window's file and command calls prove they come from that window**
  (Open WebUI `chopchat-owui:v0.13.5-2`, relay `chopchat-relay:v0.1.3`). Open WebUI now
  sends the turn's message id with each call to a PC, and the window's own key to its
  *This PC* connection only; the relay passes both on to the PC. Before, the PC could
  only go by the chat id, which any device signed in to the account knows. With plugin
  0.7.1, a call that brings neither may read but not change anything.
- A chat whose PC is offline or not set up answers without that PC's tools and says
  so, instead of failing the whole turn (Open WebUI).
- Relay: two TouchDesigner instances sharing one link no longer take it from each
  other every 30 seconds; binary frames from a PC no longer end its link; rate-limit
  memory is bounded.

### Updated

- Postgres 16.10 → 16.15 and Valkey 8.1.3 → 8.1.12 (patch releases; no data migration).

## [0.4.6] — 2026-12-09

### Fixed

- **Managed inference installs again** (knowledge-base-sync `v0.3.10`). The agent wrote
  the connection to `POST /openai/config`, which Open WebUI 0.13 does not have (it is
  `POST /openai/config/update`), so turning on *managed inference* in the dashboard
  added nothing and turning it off removed nothing. Open WebUI's OpenAI on/off switch
  is now sent back as stored.
- **The agent signs in to Open WebUI again when its sign-in expires.** Open WebUI's
  tokens last four weeks; after that, an agent that had been running for four weeks
  failed every Open WebUI call (filter, connections, banner, managed inference) until
  it was restarted.
- **The filter and the plugin window's connections are installed even when the
  manifest cannot be fetched**: a keyless stack over its weekly anonymous limit
  (`429`) or with chopchat.io unreachable. A keyless stack also repeats this setup
  once a day while it idles, so one that started before Open WebUI was ready repairs
  itself without a restart. Each step runs on its own; one failing no longer skips
  the others.
- A snapshot whose upload into Qdrant fails no longer leaves its download (~0.5 GB)
  inside the container for every retry.
- `scripts/upgrade.sh` backs up Open WebUI's database with SQLite's online backup.
  Open WebUI writes in WAL mode, so the plain file copy could miss the latest chats
  and settings. Its post-check uses `GATEWAY_PORT` from `.env` and waits for a
  recreated gateway.
- `scripts/upgrade.sh` is executable: on Linux and macOS `./scripts/upgrade.sh` said
  "Permission denied" (`bash scripts/upgrade.sh` worked).
- A wrong `WEBUI_ADMIN_PASSWORD` now says in the log that it must match the admin
  account Open WebUI created on its first start.

### Changed

- **`compose.yaml` pins the exact agent image** (`knowledge-base-sync-chopchat:v0.3.10`)
  instead of the moving `v0.3` tag, so a stack release names the agent it was tested
  with, and `git checkout <tag>` rolls the agent back too. `v0.3` keeps moving for
  older checkouts.
- README: the plugin's chat window needs plugin **0.7.0** or later (0.6.1 and older
  no longer get the TDMCP tools; see 0.4.2). Version tables in docs/upgrades.md and
  docs/verify-images.md match this release.
- **Open WebUI's keyless default OpenAI connection is removed, once.** Open WebUI
  seeds `https://api.openai.com/v1` without a key and asks it on every model list: a
  401 at best, and on an offline or firewalled machine a wait before the model picker
  fills. knowledge-base-sync removes that one entry once per stack, only while it has
  no key. Add OpenAI with your key under *Admin Settings → Connections → +*.
- **Studio profile:** Open WebUI waits for a healthy Postgres and Valkey on start
  (no crash-loop while the database comes up), and the Postgres healthcheck uses
  `POSTGRES_USER` / `POSTGRES_DB` from `.env.studio`. The default profile is
  unchanged.
- README: the anonymous limit is 8 checks per week per public IP address, shared by
  every machine behind it; studios should add a free key from the start.
- CI: pull requests run the agent tests, validate `compose.yaml` (both profiles) and
  check that every image it names pulls without a login; a push that changes
  `compose.yaml`, and every agent publish, runs the image check too.

### Upgrade notes

- **Update before Sunday 2026-12-13** if you installed before 2026-12-01: older agents
  do not trust the new manifest key (0.4.3) and stop taking new knowledge snapshots.
  `git pull --ff-only && ./scripts/upgrade.sh`.

## [0.4.5] — 2026-12-01

### Fixed

- The gateway reports its version as `0.3.6` (`GATEWAY_VERSION`), matching the `v0.3.6`
  image 0.4.4 moved to; 0.4.4 still said `0.3.5`. knowledge-base-sync uses it for the
  snapshots' minimum gateway version.

## [0.4.4] — 2026-12-01

### Added

- **My MCP servers in the plugin's chat window.** Any MCP server you add in the plugin's
  TDMCP card (on your computer, online, or one already set up in your editor) shows up as
  the tools "My MCP servers" (connection `mine`). Needs plugin 0.7.0 or later. Relay
  `v0.1.2` serves the new `mine` service; gateway `v0.3.6` lists the connection and
  knowledge-base-sync installs it.

### Changed

- Relay `v0.1.2`, gateway and rerank `v0.3.6`.

## [0.4.3] — 2026-12-01

### Changed

- **knowledge-base-sync trusts a second td manifest key** (agent `v0.3.9`). The hosted
  side moves manifest signing into Google Cloud KMS (the private key can no longer be
  read or copied). Stacks now accept snapshots signed with the original key or the KMS
  key `2b2589…f526`; a later release drops the original. Update before the knowledge
  snapshot of Sunday 2026-12-13 — older agents keep their current knowledge but stop
  taking new snapshots once the switch is made.

## [0.4.2] — 2026-12-01

### Removed

- **The `window-tdmcp` / `window-sim` connections** (plugin 0.6.1 and older). Gateway
  `v0.3.5` lists them as retired and knowledge-base-sync removes them; update the
  plugin to 0.6.2 or later (the window then uses `tdmcp` / `sim`).

### Changed

- Tool Search keeps `tdmcp_*` loaded by default (`TOOL_SEARCH_ALWAYS_LOADED`), instead
  of `window-tdmcp_*`.
- Gateway and rerank `v0.3.5`.

## [0.4.1] — 2026-11-30

### Changed

- **Shorter tool names in the plugin's chat window.** Open WebUI names a
  connection's tools `<connection>_<tool>`, so the window's TDMCP tools were
  `window-tdmcp_build_network` and the simulator's `window-sim_sim_listen`. Gateway
  `v0.3.4` serves the window's connections as `tdmcp` and `sim` (`tdmcp_build_network`,
  `sim_listen`); knowledge-base-sync installs them on the next start. Plugin
  0.6.2 uses them; the `window-*` pair stays, named for plugins up to 0.6.1.
- Gateway and rerank `v0.3.4` (also: query-split refinements; the split stays
  `heuristic` by default).

## [0.4.0] — 2026-11-30

### Added

- **The ChopChat plugin's chat window works fully self-hosted.** A new
  `relay` service (the relay the hosted chat uses, in local mode: no website)
  connects the plugin's chat window on this PC to Open WebUI: TDMCP, Files,
  coding agents (Claude Code, Codex, GitHub Copilot as chat models) and the
  PC's own models. The plugin links this PC once, with your chat sign-in
  (`CHOPCHAT_LINK_URL` in its `.env`, plugin 0.6.1 or newer); every call is
  proven by the plugin to come from its own chat window. `relay-key`
  generates the key Open WebUI uses with the relay on first start: nothing to
  set. knowledge-base-sync `0.3.7` installs the window's connections from the
  gateway (`/v1/owui/window-connections`), exactly as the hosted chat has
  them. Port `8090` on `127.0.0.1` (`RELAY_PORT`). Remote from a phone stays
  part of the hosted chat.
- **Optional chat skin.** `branding/custom-brand.css.example` holds the
  website's dark neutrals and brand accent (send button, toggles, links, focus
  rings). It is **not applied** — the stack keeps Open WebUI's stock identity
  (name, colours, logo). Copy it to your own file and point `OWUI_CUSTOM_CSS`
  at it to opt in; above 50 end users Open WebUI's licence requires its stock
  identity or an enterprise licence. See [docs/theme.md](docs/theme.md).
- **knowledge-base-sync `0.3.6`**: installs the plugin chat window's
  connections ("This PC": the machine, TDMCP and Simulator MCP connections,
  the PC's own models) pointing at the stack's relay, when `RELAY_OWUI_URL`
  and `RELAY_OWUI_KEY` are set. They come from the gateway
  (`/v1/owui/window-connections`), which serves exactly what the hosted chat
  installs, so self-host and hosted cannot drift. Groundwork for the relay in
  this stack; nothing changes until the relay service is added.

### Fixed

- **TDMCP in the plugin window with local models.** Tool Search deferred
  the window's TDMCP tools (large schemas): a local model only saw their
  names and never called them. knowledge-base-sync `0.3.8` keeps
  `window-tdmcp_*` in Open WebUI's always-loaded list (also on existing
  databases); the hosted chat gets the same from filter-sync.
- **The stack restarts without internet.** `ollama-init` pulled the embedding
  model on every start, and a pull asks the registry even when the model is
  there: offline it failed after two minutes and Open WebUI and
  knowledge-base-sync never started. A model that is present is no longer
  pulled.
- **knowledge-base-sync `0.3.5`** (same `v0.3` image tag). Three bugs kept a
  fresh install from getting the knowledge into chat:
  - the alias swap used action names Qdrant does not accept, so a new
    snapshot was restored but never switched live;
  - the agent crashed after every cycle and restarted, and `/healthz` failed
    (container unhealthy). In anonymous mode each restart re-fetched the
    manifest until the weekly anonymous limit answered `429`;
  - on a fast connection the agent reached the filter step before Open WebUI
    had finished booting, failed to sign in and left chat without the
    retrieval filter until the next restart. It now waits up to 5 minutes
    for Open WebUI.
- `GATEWAY_VERSION` is set in `.env.example` (`0.3.1`), so the gateway
  reports its real version and the manifest's gateway floor applies.
- `DASHBOARD_URL`, `KNOWLEDGE_DOWNLOAD_HOSTS` and `RECOVER_MODE` in `.env`
  now reach knowledge-base-sync. Before, the container never saw them, so
  blanking `DASHBOARD_URL` did not hide the account banner and the download
  host allowlist was not applied.
- The gateway and rerank images are now published under `ghcr.io/rgb-club`
  (`v0.3.1`); the `v0.3.0` pins pointed at images that were never published
  there.

### Changed

- **Open WebUI's in-app update notice is off.** `compose.yaml` sets
  `ENABLE_VERSION_UPDATE_CHECK=false`, because this stack pins a tested Open
  WebUI and an "update available" prompt only invites an untested upgrade.
  "See what's new" still works; set the variable to `true` in `.env` if you
  want the check (see `docs/upgrades.md`).
- **Managed inference follows the dashboard toggle.** Turning on *managed
  inference* for your key is all it takes: knowledge-base-sync checks the
  toggle every 10 minutes (`INFERENCE_CHECK_SECONDS`) and adds the connection
  to `https://inference.chopchat.io`, or removes it when you turn the toggle
  off. No `.env` setting needed; `MANAGED_INFERENCE_URL=off` opts out, a URL
  overrides the address.
- **Knowledge gateway + rerank service `v0.3.0`** (`GATEWAY_IMAGE`,
  `RERANK_IMAGE`):
  - Weak excerpts are dropped by a minimum rerank score (MiniLM 0.1, Jev
    0.08): an off-topic question gets no excerpts instead of 12.
  - Retrieval now runs the setup the hosted chat and the answer benchmarks
    use: 4 official-docs pages join the rerank pool, at most 4 excerpts per
    forum thread, forum excerpts far below the best match are dropped
    (`KNOWLEDGE_DOCS_LANE`, `KNOWLEDGE_MAX_PER_THREAD`,
    `KNOWLEDGE_MIN_RELATIVE_SCORE` in `compose.yaml`).
  - Your build no longer outranks relevance: a version match only breaks
    near-ties between equally relevant excerpts, and documentation pages are
    never moved up for matching your build.
  - The search decision skips accepted offers ("yes — run it", "the first
    one") and sees the end of long answers, where the offers are.
  - Retrieval filter `1.11.0`: follow-ups like "yes, run it" are searched
    with the previous question and the previous answer's key terms, so the
    search finds the topic the message never names.
  - Jev (with your own key) now uses `jev_noul` for reranking — the best
    benchmark result, and the mode with a calibrated minimum score.
  - The rerank service loads its model at startup, so the first question
    after a restart is no longer slow or unranked.

- **Open WebUI `v0.11.3` → `v0.13.5`**, now as
  `ghcr.io/rgb-club/chopchat-owui:v0.13.5-1`: the upstream release plus our
  backend patches (coding agents as chat models in the plugin's window,
  complete account deletion), with Open WebUI's branding and interface
  unchanged; the same server code the hosted chat runs. `OPENWEBUI_IMAGE`
  overrides it (`OPENWEBUI_VERSION` is no longer used). Brings two-factor
  sign-in and shared chats with replies (0.12), tabs and terminals, MCP Apps,
  comments and a notification inbox, agents/automations (0.13), machines and
  folder workspaces (0.13.4/0.13.5), and the security fixes released across
  0.12.4–0.13.5 (0.13.5's advisory: "update promptly").
  The database migrates on first start and **does not downgrade**: take the
  `scripts/upgrade.sh` backup (or `pg_dump` on the studio profile) before
  updating, and never run two Open WebUI versions against one database. OWUI's
  own RAG top-k is pinned to the pre-0.13 value (3) in `compose.yaml`;
  community retrieval is unaffected. Full upstream notes:
  <https://github.com/open-webui/open-webui/releases>.
- **knowledge-base-sync `0.3.1`** (same `v0.3` image tag):
  - the retrieval filter is now switched **on** after install. Open WebUI
    creates functions inactive and only runs active global filters, so a fresh
    stack could run without community knowledge until an admin enabled it by
    hand;
  - filter updates send the function `id` Open WebUI requires; before, every
    update after the first install was refused and the stack kept the old
    filter (logged only as a warning);
  - valves are merged over the stored ones instead of replacing them, so
    values set in Admin → Functions survive each cycle;
  - an unchanged filter is no longer rewritten, which keeps Open WebUI's new
    function version history to real changes.
- **Account banner.** knowledge-base-sync `0.3.2` (same `v0.3` image tag) installs a
  dismissible "Your account" banner in Open WebUI linking to the dashboard on
  the website (credits, attribution, the self-host key) — there is no
  self-hosted dashboard. A stack with `KNOWLEDGE_API_KEY` is treated as the
  account holder's ("open your dashboard"); without a key the banner still
  shows and invites a sign-in, so a user who has an account but no key in
  `.env` (e.g. registered for attribution) is never locked out. Override the
  base with `DASHBOARD_URL`, or set it empty to hide the banner.
- **Managed inference from the stack.** knowledge-base-sync `0.3.3` (same `v0.3` image
  tag). Set `MANAGED_INFERENCE_URL` **and** turn on *managed inference* for the
  key (Dashboard → self-host → the per-key toggle), and knowledge-base-sync installs an
  OpenAI-compatible connection pointing at the platform's inference, so chat can
  use our models paid from your prepaid credits (1:1, no token markup) instead
  of running your own. Off by default: with the URL empty, or the toggle off, no
  connection is installed and nothing about inference leaves your machine. In
  this mode your prompts and the knowledge excerpts your stack attaches are sent
  to us (and on to the model provider). Existing connections, including your
  own, are preserved.
- **Platform skills.** knowledge-base-sync installs the skills the gateway bundles
  (`GET /v1/skills/<platform>`) as Open WebUI workspace skills, readable by
  every user — with Open WebUI's Skills tool the model finds and loads them on
  its own. vvvvibe ships the 14 vvvv gamma skills by Tebjan Halm
  ([vvvv-skills](https://github.com/tebjan/vvvv-skills), CC-BY-SA-4.0).
  Skills you switch off stay off; your own skills are never touched.
- **Retrieval filter `1.7.0`** (served by the gateway):
  - attached PDF and Office files reach the model as the text Open WebUI
    extracted at upload, never as raw container bytes; a document without
    extractable text gets a visible note;
  - new `request` step: when a bridge tool result brings the session digest
    during a turn, it is added to the context right away, and a different
    build or new errors trigger one extra, version-aware lookup
    (`SESSION_REQUERY`, on by default).
- **Manifest signing key built in.** knowledge-base-sync ships the platform's public
  Ed25519 key and verifies every snapshot with it — the anonymous first pull
  and registered weekly updates need nothing in `.env` beyond (optionally)
  `KNOWLEDGE_API_KEY`. `MANIFEST_VERIFY_KEY` stays as an override and accepts
  several comma-separated keys for a signing-key rotation.
  (Since the 2026-10-19 security update knowledge-base-sync required the key in `.env`
  and refused to start without it, which broke the zero-setup first pull.)
- **Tool Search on by default** (`ENABLE_TOOL_SEARCH`, Open WebUI ≥ 0.12):
  Open WebUI's large built-in tool definitions are loaded on demand instead of
  with every request — about 2,400 tokens less per model call. Knowledge tools
  and `ask_user` stay loaded. Applies to fresh installs; on an existing stack
  turn it on in Admin → Settings → Interface (a stored setting wins over env).
- **`scripts/upgrade.sh`** copies the OWUI SQLite database to
  `./owui-webui-<timestamp>.db` before upgrading the default profile.
- **Open WebUI's Ollama connection points at your own Ollama.** On a fresh
  install `OLLAMA_BASE_URL` now defaults to `http://host.docker.internal:11434`
  (Ollama on this machine, overridable in `.env`) instead of the bundled
  embedding-only container, which used to show `nomic-embed-text` in the chat
  model picker. Embeddings are pinned to the bundled container separately
  (`RAG_OLLAMA_BASE_URL`).
- **Open WebUI no longer receives `KNOWLEDGE_API_KEY` and `TYPESAFE_API_KEY`.**
  It reads all of `.env`; those two keys belong to other services and are now
  blanked for the `open-webui` container.

### Fixed

- **Gateway and rerank image pins** now default to `:v0.3.0` (were
  `:v0.1`, older than every published gateway release).

- **Local model servers are reachable on Linux.** `open-webui` now maps
  `host.docker.internal` to the host (`extra_hosts`), so an Ollama or LM Studio
  connection to `http://host.docker.internal:…` works on Linux as it already
  did on Docker Desktop. The README covers the one Linux-side step: the server
  must listen beyond loopback.

### Docs

- [docs/reranking.md](docs/reranking.md): reranking and the search decision
  — local (default), Jev with your own key, or none. `.env.example` lists the
  same options.

- README: GPU notes — local models use the GPU through their own server; Open
  WebUI's `-cuda` image only speeds up its voice input (Whisper), with the
  override needed to use it.

- README: the Quickstart now includes connecting a chat model, and the new
  *Connect a chat model* section lists which key goes where (`.env` vs Open
  WebUI) with connection values for OpenRouter, OpenAI, Anthropic, LM Studio,
  llama.cpp/vLLM and Ollama. `.env.example` documents seeding connections from
  `.env` (first start only).

### Upgrade notes

- **Version pins in your `.env` hold the stack back.** Older `.env.example`
  files set `GATEWAY_IMAGE`, `RERANK_IMAGE`, `GATEWAY_VERSION`,
  `KNOWLEDGE_BASE_SYNC_IMAGE`, `QDRANT_VERSION` and `OLLAMA_VERSION`, and a
  value in `.env` wins over `compose.yaml`: your stack would keep the old
  gateway, which cannot serve the plugin window's connections. `upgrade.sh`
  now lists such pins and offers to comment them out (`--fix-pins` without
  asking); `.env.example` sets none any more. By hand: comment those lines
  out, and delete `OPENWEBUI_VERSION`.
- **The knowledge agent was renamed** `kb-sync` → `knowledge-base-sync`. The
  compose service and container are now `knowledge-base-sync` /
  `chopchat-knowledge-base-sync`, the image is
  `ghcr.io/rgb-club/knowledge-base-sync-chopchat`, and the `.env` override
  is `KNOWLEDGE_BASE_SYNC_IMAGE` (the old `KB_SYNC_IMAGE` is ignored). The
  agent state volume is now `knowledge_base_sync_state`; the old
  `kb_sync_state` is left untouched and a new, empty volume starts, so the
  agent re-downloads the current snapshot once. `upgrade.sh` now runs
  `docker compose up -d --remove-orphans`, which retires the old `kb-sync`
  container — if you update by hand, pass `--remove-orphans` (or
  `docker rm -f chopchat-kb-sync`) so two agents never sync at once.
- **Open WebUI migrates its database** in `v0.12.0`, `v0.12.1`, `v0.12.4`,
  `v0.12.5`, `v0.13.0`, `v0.13.1` and `v0.13.5` (chat messages move to their
  own table: give it time on a large database); a migrated database does not open on an
  older version. `upgrade.sh` backs up the default SQLite database; on the
  studio profile take the Postgres dump it asks for. Rolling back means
  restoring that backup together with the old pin.
- **Studio profile with several OWUI replicas**: update all of them at once —
  Open WebUI does not support rolling updates across this schema change.
- **`OPENWEBUI_VERSION` is no longer read**: Open WebUI comes from
  `compose.yaml` (`chopchat-owui`). Delete the line from your `.env`; to pin
  a digest use `OPENWEBUI_IMAGE` (docs/verify-images.md). A `-cuda` pin has
  no equivalent yet: the stack runs Open WebUI on the CPU.
- **Plugin users**: update the ChopChat plugin to 0.6.1 or newer and add
  `CHOPCHAT_LINK_URL=http://127.0.0.1:8090/link` next to `OWUI_URL` in its
  `.env` (README → "The ChopChat plugin"). Open WebUI 0.13.4 removed the
  page's own connections the older plugin used here.
- **Two new services** (`relay-key`, `relay`) and two volumes
  (`relay_keys`, `relay_state`); `upgrade.sh` starts them. Port 8090 must be
  free on `127.0.0.1` (or set `RELAY_PORT`).
- **Existing stacks keep their Ollama connection** (Open WebUI stores it in
  its database). If `nomic-embed-text` shows up as a chat model, open *Admin
  Settings → Connections* and change the Ollama URL to
  `http://host.docker.internal:11434`, or switch that connection off if you
  run no Ollama on this machine. Embeddings are not affected.
- Optional, new in Open WebUI: `ENABLE_VALVE_ENCRYPTION=true` stores filter
  valves (including the knowledge API key) encrypted with `WEBUI_SECRET_KEY` —
  keep that key stable afterwards, a new key cannot decrypt the old valves.

## [0.3.0] — 2026-10-14

### Added

- **Stack compatibility gate.** The signed knowledge manifest can now carry
  `min_stack_version` / `min_gateway_version`. A stack below those floors
  refuses a *new* snapshot (nothing is touched, the previous snapshot keeps
  serving) and logs the exact update command. Previously: an old stack
  applied snapshots it could not fully use.
- **"Update available" signal.** The manifest's `stack_release` pointer is
  logged once per cycle, and `GET /healthz` on the knowledge-base-sync container now
  reports `agent_version` + `stack_update`. Informational only — nothing
  ever auto-updates.
- **`scripts/upgrade.sh`** — the supported update flow: `.env` preflight
  (`docker compose config -q`), studio-profile backup reminder,
  `git pull --ff-only`, image pull, rollout, post-checks (gateway `/health`,
  knowledge-base-sync logs). `--dry-run` shows the plan.
- **`docs/upgrades.md`** — versioning policy, compatibility matrix,
  breaking-change handling, rollback.
- The gateway reports its own version (`GATEWAY_VERSION` → `/health` +
  `X-Gateway-Version` header on `/v1/filters/{id}`), which is what the
  compatibility gate reads.

### Changed

- knowledge-base-sync default pin `v0.2` → **`v0.3`** (the gate needs the new agent).
- The OWUI filter is served with the gateway version alongside the filter
  version (one artifact, same as before).

### Upgrade notes

- Nothing to migrate. Run `./scripts/upgrade.sh`; knowledge-base-sync restarts on the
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
  knowledge-base-sync agent that pulls, verifies (Ed25519) and atomically installs
  knowledge snapshots.
