# API keys

Self-hosting the chat is free, but knowledge snapshots require an account and
an API key. The key lets us rate-limit pulls, revoke abusive users, and keep
the forum-content redistribution inside our terms of use.

## Creating a key

1. Register / log in at https://chopchat.ai
2. Dashboard → **self-host** → *create key*.
3. The full key (`nak_td_…`) is shown **once** — copy it into
   `.env` as `KNOWLEDGE_API_KEY`.

## Rate limits

| Action | Limit (default) |
|--------|-----------------|
| Manifest checks | a few per key per week (the agent checks weekly by design) |
| Snapshot downloads | a few per key per week |
| Attribution logging (opt-in) | counted with snapshot traffic |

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

- Snapshot pulls (`kb-sync`) and the **Wizard** — the knowledge-only MCP for
  IDE agents. The hosted Wizard (`https://chopchat.ai/mcp`) and the
  [chopchat-wizard](https://github.com/justrtfm-ai/chopchat-wizard) stdio tool
  use the same account system and the same key; queries are metered per key.
- Self-hosted Wizard queries hit your **local** Qdrant (the snapshots you
  already pulled) — no hosted access at query time.
