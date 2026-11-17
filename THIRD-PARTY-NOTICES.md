# Third-Party Notices

This repository's own code is MIT (see `LICENSE`). The stack pulls images and
data at runtime; those components keep their own licences. Nothing below is
relicensed by us.

## Images pulled by `compose.yaml`

| Image | Licence | Notes |
|---|---|---|
| `ghcr.io/open-webui/open-webui` | BSD-3-Clause + branding clause | chat UI, not modified |
| `qdrant/qdrant` | Apache-2.0 | vector database |
| `ollama/ollama` | MIT | used for embeddings only in this stack |
| `postgres` (`studio` profile) | PostgreSQL Licence | OWUI database |
| `valkey/valkey` (`studio` profile) | BSD-3-Clause | OWUI cache/queue |
| `python:3.12-slim` | PSF-2.0 + Debian package licences | base image for `knowledge-base-sync` |

### Open WebUI

Open WebUI is © its authors, licensed **BSD-3-Clause** with an additional
branding condition. Clause 4 of its `LICENSE` prohibits altering, removing,
obscuring or replacing any "Open WebUI" branding (name, logo or other
identifying marks) **in any deployment or distribution**, except where:

1. the deployment has no more than **50 end users** in any rolling 30-day
   period;
2. the copyright holder has given specific prior written permission; or
3. the operator holds an enterprise licence permitting it.

This stack defaults to Open WebUI's stock identity: `WEBUI_NAME=Open WebUI`,
an empty `branding/custom.css`, and the stock logo/favicon/splash. The optional
brand skin (`branding/custom-brand.css.example`) is not applied. Open WebUI's
published guidance is explicit that rebranding and co-branding are prohibited
"in any form" above the threshold, that a composite name or a "powered by"
credit is **not** sufficient, and that a deployment-level colour scheme counts
as branding. If you opt in above that threshold, hold an enterprise licence or
written permission:

- https://github.com/open-webui/open-webui/blob/main/LICENSE
- https://docs.openwebui.com/license (branding, attribution and customization guidelines)
- `webui.db` and the Open WebUI data volume remain subject to the same licence.

## Models

- `nomic-embed-text` (the pinned embedding model) — **Apache-2.0**, pulled
  into the local Ollama container by `ollama-init`.
- `crossencoder_minilm` (default local reranker) and the optional
  `qwen3_reranker_*` arms — **Apache-2.0**, bundled in the `rerank` image.
- Jev (`jev_noul`) — optional, only when you configure it with **your own**
  TypeSafe API key; governed by TypeSafe's terms of service.

## Components built from our source

| Component | Licence |
|---|---|
| this repo — compose files, `knowledge-base-sync` agent, scripts, docs | **MIT** |
| `knowledge-gateway` image | **Business Source License 1.1** |
| `rerank` image | **Business Source License 1.1** |
| knowledge snapshots (the Knowledge Index) | **Self-Hosted Software + Knowledge Licence, Part B** |

Self-hosting and commercial internal use are permitted. Not permitted:
hosting or reselling the gateway/rerank images as a service to third parties
for monetary compensation, or redistributing/extracting the Knowledge Index
as a competing product or service. The Knowledge Index may contain material
derived from third-party sources; rights in that material remain with its
owners. Full terms:

- https://chopchat.io/legal/self-hosted-licence

## `knowledge-base-sync` dependencies (bundled in the image)

- `requests` — Apache-2.0
- `PyNaCl` — Apache-2.0
- Python runtime and Debian base packages — see the `python:3.12-slim` image
  licence information.

## Trademarks

TouchDesigner and Derivative are trademarks of Derivative Inc. Open WebUI,
Qdrant, Ollama, Valkey, PostgreSQL, TypeSafe and their logos are trademarks
of their respective owners. This project is independent and is not affiliated
with or endorsed by them.
