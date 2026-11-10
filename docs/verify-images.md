# Verifying the images

The three images this stack pulls from GHCR (`knowledge-gateway`,
`rerank-service`, `knowledge-base-sync-chopchat`) are built **and signed** by
GitHub Actions using keyless Sigstore — the signature is bound to the publishing
workflow's GitHub OIDC identity, so there is no long-lived signing key to leak or
rotate.

| image | published by |
|---|---|
| `ghcr.io/justrtfm-ai/knowledge-gateway` | `justrtfm-ai/rag-pipeline` · `publish-images.yml` |
| `ghcr.io/justrtfm-ai/rerank-service` | `justrtfm-ai/rag-pipeline` · `publish-images.yml` |
| `ghcr.io/justrtfm-ai/knowledge-base-sync-chopchat` | `justrtfm-ai/chopchat-self` · `publish-agent.yml` |

This is separate from the **snapshot manifest** signature, which the
`knowledge-base-sync` agent verifies automatically with a built-in key — nothing
to configure (see the README). This page is about the container images.

## Check a signature

With [cosign](https://docs.sigstore.dev/cosign/installation/) installed:

```bash
cosign verify ghcr.io/justrtfm-ai/knowledge-gateway:v0.1 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp 'https://github.com/justrtfm-ai/rag-pipeline/.github/workflows/publish-images.yml@.*'

cosign verify ghcr.io/justrtfm-ai/rerank-service:v0.1 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp 'https://github.com/justrtfm-ai/rag-pipeline/.github/workflows/publish-images.yml@.*'

cosign verify ghcr.io/justrtfm-ai/knowledge-base-sync-chopchat:v0.3 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp 'https://github.com/justrtfm-ai/chopchat-self/.github/workflows/publish-agent.yml@.*'
```

A non-zero exit means the image is not the one the workflow published — do not
run it.

## Pin by digest

A tag is mutable (it can be re-pointed); a digest is the exact bytes. After
verifying, pin the images your stack runs:

```bash
docker buildx imagetools inspect ghcr.io/justrtfm-ai/knowledge-gateway:v0.1 | grep -i digest
# Digest: sha256:…
```

Then set the overrides in `.env` (the compose reads these):

```env
GATEWAY_IMAGE=ghcr.io/justrtfm-ai/knowledge-gateway@sha256:…
RERANK_IMAGE=ghcr.io/justrtfm-ai/rerank-service@sha256:…
KNOWLEDGE_BASE_SYNC_IMAGE=ghcr.io/justrtfm-ai/knowledge-base-sync-chopchat@sha256:…
```

`docker compose pull` then only ever fetches those exact bytes; you bump a digest
consciously to take a new release.
