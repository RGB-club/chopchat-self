# Studio scaling (Postgres + Redis)

The default stack runs Open WebUI on its internal SQLite — ideal for a single
user or a small studio. When you need multiple instances, shared logins at
scale, WebSocket coordination and guaranteed token revocation, switch to the
scaled variant **inside the same compose file**.

## Enabling the studio profile

1. Copy the studio env file and set a strong password:
   ```bash
   cp .env.studio.example .env.studio
   # edit .env.studio → POSTGRES_PASSWORD + the same password inside DATABASE_URL
   ```
2. Start with the profile:
   ```bash
   docker compose --profile studio up -d
   ```
   This starts `postgres` and `valkey` in addition to the base services. OWUI
   reads `DATABASE_URL` / `REDIS_URL` / `WEBSOCKET_MANAGER` from `.env.studio`
   (the file is optional by design: absent → SQLite default, no Redis,
   in-memory websockets).

`REDIS_URL` on its own is **not** enough for more than one instance: the studio
env file also sets `WEBSOCKET_MANAGER=redis` and `ENABLE_WEBSOCKET_SUPPORT=true`,
which coordinate WebSocket streams across instances. Without them a second
instance drops WebSocket streams with 403s and logins flap between instances.
Never set these in the default profile — there is no `valkey` container to
talk to.

## ⚠ SQLite → Postgres migration caveat

OWUI **migrates its schema to Postgres automatically on first start** with
`DATABASE_URL` set — but it does **not** migrate your existing SQLite data.

- Fresh install (no chats/users yet): just enable the profile. Nothing to do.
- Existing install with real users/chats: migrate **before** people start
  depending on it. Options:
  - community export/import scripts (OWUI discussions host several maintained
    SQLite→Postgres migrators), or
  - start fresh on Postgres and keep the old volume around (`owui_data`) as a
    read-only archive.

Do the migration **before** users accumulate — it's a one-way switch.

## Multi-instance

With Postgres + Redis in place you can scale OWUI horizontally:

- set `UVICORN_WORKERS=1` per container and run **more containers** behind a
  load balancer (scale > 1 with replicas of the same container is also fine),
- set `ENABLE_DB_MIGRATIONS=false` on all replicas but one,
- keep `WEBUI_SECRET_KEY` identical across replicas (it already lives in
  `.env`); if you enable OAuth, `OAUTH_SESSION_TOKEN_ENCRYPTION_KEY` must match
  across replicas too.

The `knowledge-base-sync` agent does not need changes: it talks to the same local Qdrant,
so every OWUI instance sees the same knowledge.

## Shared uploads

Every replica must see the same uploads and generated files. On a single host
the `owui_data` volume is shared by all replicas automatically. Across **hosts**
it is not: each machine has its own volume and uploads diverge. Put `data/` on
shared storage (RWX) or use an S3-compatible bucket and set
`STORAGE_PROVIDER=s3` (with the usual `S3_*` credentials) so every replica
reads the same objects.

## Keep the vector store on Qdrant

Do **not** move OWUI's vector store to `pgvector` for scaling. knowledge-base-sync, the
retrieval filter and the gateway all read the `qdrant` service directly, so
changing `VECTOR_DB` away from `qdrant` breaks community retrieval. Qdrant is
also what makes multi-instance safe here: OWUI's default ChromaDB is a local
SQLite store that is not safe for forked or multiple workers, and the bundled
`postgres:16.10-alpine` ships no pgvector extension anyway.

## Database tuning

Under load you may need a larger Postgres connection pool. Each OWUI process
keeps its own, so the effective ceiling is
`(DATABASE_POOL_SIZE + DATABASE_POOL_MAX_OVERFLOW) × replicas × workers`:

```bash
DATABASE_POOL_SIZE=15          # default 5
DATABASE_POOL_MAX_OVERFLOW=20  # default 10
```

Keep that total well below the server's `max_connections` — the bundled
Postgres defaults to 100. On Postgres with adequate resources
`DATABASE_ENABLE_SESSION_SHARING=true` also helps at high concurrency. If
valkey connection exhaustion appears instead, raise its `maxclients`; the
compose default (`--timeout 1800`, `--maxclients 10000`) already matches Open
WebUI's recommendations.

## Exposing the studio chat to the internet

The compose binds OWUI to `127.0.0.1`-reachable ports only via
`${WEBUI_PORT}`. For public exposure put a TLS-terminating reverse proxy
(Caddy/Nginx/your platform's edge) in front; set
`WEBUI_URL=https://your.domain` in `.env.studio` so OWUI generates correct
links. Do not expose Qdrant; the sync agent handles knowledge updates.
