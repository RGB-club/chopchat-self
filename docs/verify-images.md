# Verifying the images

The five images this stack pulls from GHCR (`chopchat-owui`, `chopchat-relay`,
`knowledge-gateway`, `rerank-service`, `knowledge-base-sync-chopchat`) are built
**and signed** by
GitHub Actions using keyless Sigstore — the signature is bound to the publishing
workflow's GitHub OIDC identity, so there is no long-lived signing key to leak or
rotate.

| image | published by |
|---|---|
| `ghcr.io/rgb-club/knowledge-gateway` | `RGB-club/rag-pipeline` · `publish-images.yml` |
| `ghcr.io/rgb-club/rerank-service` | `RGB-club/rag-pipeline` · `publish-images.yml` |
| `ghcr.io/rgb-club/knowledge-base-sync-chopchat` | `RGB-club/chopchat-self` · `publish-agent.yml` |
| `ghcr.io/rgb-club/chopchat-owui` | `RGB-club/platform-infra` · `publish-owui.yml` |
| `ghcr.io/rgb-club/chopchat-relay` | `RGB-club/platform-infra` · `publish-relay.yml` |

This is separate from the **snapshot manifest** signature, which the
`knowledge-base-sync` agent verifies automatically with a built-in key — nothing
to configure (see the README). This page is about the container images.

## Check a signature

With [cosign](https://docs.sigstore.dev/cosign/installation/) installed:

```bash
cosign verify ghcr.io/rgb-club/knowledge-gateway:v0.3.6 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp 'https://github.com/RGB-club/rag-pipeline/.github/workflows/publish-images.yml@.*'

cosign verify ghcr.io/rgb-club/rerank-service:v0.3.6 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp 'https://github.com/RGB-club/rag-pipeline/.github/workflows/publish-images.yml@.*'

cosign verify ghcr.io/rgb-club/chopchat-owui:v0.13.5-1 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp 'https://github.com/RGB-club/platform-infra/.github/workflows/publish-owui.yml@.*'

cosign verify ghcr.io/rgb-club/chopchat-relay:v0.1.2 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp 'https://github.com/RGB-club/platform-infra/.github/workflows/publish-relay.yml@.*'

cosign verify ghcr.io/rgb-club/knowledge-base-sync-chopchat:v0.3.10 \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp 'https://github.com/RGB-club/chopchat-self/.github/workflows/publish-agent.yml@.*'
```

A non-zero exit means the image is not the one the workflow published — do not
run it.

## Pin by digest

A tag is mutable (it can be re-pointed); a digest is the exact bytes. After
verifying, pin the images your stack runs:

```bash
docker buildx imagetools inspect ghcr.io/rgb-club/knowledge-gateway:v0.3.6 | grep -i digest
# Digest: sha256:…
```

Then set the overrides in `.env` (the compose reads these):

```env
GATEWAY_IMAGE=ghcr.io/rgb-club/knowledge-gateway@sha256:…
RERANK_IMAGE=ghcr.io/rgb-club/rerank-service@sha256:…
OPENWEBUI_IMAGE=ghcr.io/rgb-club/chopchat-owui@sha256:…
RELAY_IMAGE=ghcr.io/rgb-club/chopchat-relay@sha256:…
KNOWLEDGE_BASE_SYNC_IMAGE=ghcr.io/rgb-club/knowledge-base-sync-chopchat@sha256:…
```

`docker compose pull` then only ever fetches those exact bytes; you bump a digest
consciously to take a new release.
