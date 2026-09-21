# Attribution & telemetry (opt-in)

The knowledge snapshots carry **contributor metadata inside every vector
payload** (usernames, roles, thread links). The OWUI filter renders the
"Contributors (N)" chip purely from that local data — **nothing leaves your
machine by default**.

The self-host filter always runs in its offline mode (there is no knowledge
gateway in the self-host stack — the chip is computed from a direct local
Qdrant query, exactly one extra embedding per chat).

## Opting in to attribution logging

Optionally, the filter can log retrievals back to our hosted attribution API
(query text, session id, retrieved chunk ids). This is what feeds the
community **leaderboard** and the **revenue share** for forum authors — if you
find the knowledge useful, opting in sends credit to the people who wrote it.

Configure either via **OWUI Admin → Functions → the attribution filter →
Valves**:

| Valve | Value |
|-------|-------|
| `ATTRIBUTION_API_URL` | hosted attribution API URL (documented on the website dashboard) |
| `ATTRIBUTION_API_KEY` | your knowledge API key |

Leave `ATTRIBUTION_API_URL` empty (default) to stay fully offline.

## Verifying

With telemetry off, no outbound calls to the attribution API occur. You can
confirm in the container logs: without the valve set you will only see local
Qdrant/Ollama activity.

## Where the agent's OWUI credentials fit

`kb-sync` uses `WEBUI_ADMIN_EMAIL`/`WEBUI_ADMIN_PASSWORD` **locally** to
install the filter function into your OWUI — these credentials never leave
your machine. They are only used against `http://open-webui:8080` inside the
compose network.
