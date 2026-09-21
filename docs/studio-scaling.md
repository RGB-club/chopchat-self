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
   reads `DATABASE_URL` / `REDIS_URL` from `.env.studio` (the file is optional
   by design: absent → SQLite default).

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
  `.env`).

The `kb-sync` agent does not need changes: it talks to the same local Qdrant,
so every OWUI instance sees the same knowledge.

## Exposing the studio chat to the internet

The compose binds OWUI to `127.0.0.1`-reachable ports only via
`${WEBUI_PORT}`. For public exposure put a TLS-terminating reverse proxy
(Caddy/Nginx/your platform's edge) in front; set
`WEBUI_URL=https://your.domain` in `.env.studio` so OWUI generates correct
links. Do not expose Qdrant; the sync agent handles knowledge updates.
