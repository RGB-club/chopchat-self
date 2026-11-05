# API keys (optional — automatic updates)

Self-hosting the chat is free, and the first knowledge snapshot downloads
**without any account** (anonymous bootstrap). What registration unlocks:

- **Automatic weekly updates** — the knowledge-base-sync agent checks by itself (in
  anonymous mode it pulls once per container start, so a restart is the manual
  "check for updates").
- The **hosted Wizard** (`https://knowledge.chopchat.io/mcp` and the stdio
  tool) — that always needs a key, it is metered per account.
- The key lets us rate-limit pulls, revoke abusive users, and keep the
  forum-content redistribution inside our terms of use.

## Anonymous bootstrap (no key)

Works out of the box: leave `KNOWLEDGE_API_KEY` empty in `.env`. The agent
pulls the current snapshot once, then idles; `docker compose restart knowledge-base-sync`
manually re-checks for a newer snapshot. Anonymous pulls are rate-limited on
the server **per IP per week** — fine for a first install plus occasional
manual checks, deliberately too tight to sustain automatic polling. If you
hit that cap you'll get a clear `429` pointing at registration.

Chat retrieval in bootstrap mode needs no key at all: the gateway is part of
the default stack and is open while it has no API keys.

## Creating a key

1. Register / log in at https://chopchat.io
2. Dashboard → **self-host** → *create key*.
3. The full key (`nak_td_…`) is shown **once** — copy it into
   `.env` as `KNOWLEDGE_API_KEY`, then `docker compose up -d` again.

## Rate limits

| Action | Limit (default) |
|--------|-----------------|
| Manifest checks, per key | 10 per key per week (the agent checks weekly by design) |
| Manifest checks, anonymous | 8 per IP per week (bootstrap + manual checks) |
| Snapshot downloads | a few per key/week (presigned URL comes with each manifest) |
| Hosted knowledge reads (Wizard / MCP / REST), free plan | 5 per day |
| Hosted knowledge reads, paid plans | unlimited — the 5/day cap is free-plan only |
| Local (self-host) knowledge reads | unmetered — nothing leaves your box |

The daily knowledge-quota covers **reads**, not chat turns: a query the
requery decision skips costs nothing, so "ok thanks"-style follow-ups never
consume your budget. In the hosted chat the same cap applies per assistant
turn that retrieves knowledge; BYOK inference and managed-model inference are
not metered by it.

Limits are enforced server-side per key. The sync agent backs off
automatically on `429` and retries later — your chat keeps serving the last
applied snapshot in the meantime.

## Revocation

Revoke a key any time from the same dashboard page. A revoked key gets `403`
on the next sync; the local stack keeps running on the last snapshot until
you issue a new key.

## What the key is NOT for

- Redistributing snapshots or their contents to third parties.
- Sharing keys between users or reselling access (each user registers their
  own free account).

## What the key IS for

- Snapshot pulls (`knowledge-base-sync`) and the **Wizard** — the knowledge-only MCP for
  IDE agents. The hosted Wizard (`https://knowledge.chopchat.io/mcp`) and the
  [chopchat-wizard](https://github.com/justrtfm-ai/chopchat-wizard) stdio tool
  use the same account system and the same key; queries are metered per account.
- Self-hosted Wizard queries hit your **local** Qdrant (the snapshots you
  already pulled) — no hosted access at query time, nothing metered. Your
  `nak_td_…` key is not valid there: run the wizard with `--local` and leave
  the key empty; the local gateway is open while it has no API keys of its own.
