# Attribution & telemetry (self-host)

Contributor metadata (user ids, roles, thread links) travels **inside every
vector payload** of the snapshots, so attribution can be computed locally.

## How the chip works here

Self-host chat retrieval goes through the **local knowledge gateway**
(`/v1/query`), which returns the chunks *plus the contributors behind them*.
The OWUI filter renders the "Contributors (N)" chip from that answer. No query
text, no session ids, and no contributor data ever leave your box by default —
there is no opt-in switch, because there is nothing to switch on.

## Why local reads never pay anyone

The community payout ledger is **hosted-only infrastructure**. Concretely:

- Your gateway writes its attribution log to the local `gateway_state`
  volume (SQLite) — useful for your own inspection, unreachable from outside.
- The gateway image contains the wallet-sync code that credits the hosted
  ledger, but it is gated behind `ATTRIBUTION_SYNC_ENABLED` **and** an
  internal website secret. The self-host stack sets neither, so the sync is
  skipped and logged as skipped.
- Your `nak_td_…` website key does not authenticate against a local gateway
  either — it is a hosted-credential. The local gateway is open (anonymous)
  while it has no API keys of its own.

This is deliberate: an attribution credit that could be produced on a private
machine would be trivially farmable. Self-host credit is the chip.

## Verifying

`docker compose logs knowledge-gateway` shows the local attribution writes
(and the `wallet sync skipped` line, should the payout distribution ever be
triggered). With no `WEBSITE_INTERNAL_*` variables in the stack, nothing
leaves the compose network except the weekly snapshot pull from the knowledge
API.

## Where the agent's OWUI credentials fit

`knowledge-base-sync` uses `WEBUI_ADMIN_EMAIL`/`WEBUI_ADMIN_PASSWORD` **locally** to
install the retrieval filter (fetched from the local gateway) into your OWUI
and to set its valves. These credentials never leave your machine: they are
only used against `http://open-webui:8080` inside the compose network.
