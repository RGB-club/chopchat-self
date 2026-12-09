#!/usr/bin/env python3
"""Check that every image the stack names can be pulled anonymously.

A stack release pins exact tags; a tag that was never published (a red
publish run) or a private package means `docker compose up` fails for
everyone who installs it. Asks each registry for the manifest the way an
anonymous `docker pull` does (token from the WWW-Authenticate challenge).

    docker compose --profile studio config --images | sort -u \
      | xargs python3 scripts/check-images.py

Standard library only. Exit 1 when any image is missing or private.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


def split_ref(ref: str) -> tuple[str, str, str]:
    """'qdrant/qdrant:v1' → ('registry-1.docker.io', 'qdrant/qdrant', 'v1')."""
    name, _, digest = ref.partition("@")
    tag = "latest"
    last = name.rsplit("/", 1)[-1]
    if ":" in last:  # also for name:tag@sha256:…, where the digest decides
        name, tag = name.rsplit(":", 1)
    if digest:
        tag = digest
    first = name.split("/", 1)[0]
    if "/" in name and ("." in first or ":" in first or first == "localhost"):
        registry, repo = name.split("/", 1)
    else:
        registry, repo = "registry-1.docker.io", name
    if registry == "docker.io":
        registry = "registry-1.docker.io"
    if registry == "registry-1.docker.io" and "/" not in repo:
        repo = f"library/{repo}"
    return registry, repo, tag


def _get(url: str, headers: dict) -> int:
    req = urllib.request.Request(url, headers=headers, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise
        return exc.code


def check(ref: str) -> tuple[bool, str]:
    registry, repo, tag = split_ref(ref)
    url = f"https://{registry}/v2/{repo}/manifests/{tag}"
    headers = {"Accept": ACCEPT}
    try:
        status = _get(url, headers)
    except urllib.error.HTTPError as exc:
        challenge = exc.headers.get("WWW-Authenticate", "")
        params = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
        if not challenge.lower().startswith("bearer") or "realm" not in params:
            return False, f"401 without a bearer challenge ({challenge!r})"
        query = {k: v for k, v in params.items() if k in ("service", "scope")}
        query.setdefault("scope", f"repository:{repo}:pull")
        token_url = f"{params['realm']}?{urllib.parse.urlencode(query)}"
        try:
            with urllib.request.urlopen(token_url, timeout=30) as r:
                body = json.load(r)
        except urllib.error.HTTPError as tok_exc:
            return False, f"no anonymous token (HTTP {tok_exc.code})"
        token = body.get("token") or body.get("access_token")
        if not token:
            return False, "no anonymous token"
        try:
            status = _get(url, {**headers, "Authorization": f"Bearer {token}"})
        except urllib.error.HTTPError as exc2:
            status = exc2.code
    if status == 200:
        return True, "ok"
    return False, f"HTTP {status}" + (" (missing or private)" if status in (401, 403, 404) else "")


def main(argv: list[str]) -> int:
    refs = [a.strip() for a in argv if a.strip()]
    if not refs:
        print("usage: check-images.py IMAGE [IMAGE …]", file=sys.stderr)
        return 2
    failed = 0
    for ref in refs:
        try:
            ok, why = check(ref)
        except (OSError, ValueError) as exc:  # registry unreachable, bad reply
            ok, why = False, f"registry error: {exc}"
        print(f"{'ok  ' if ok else 'FAIL'} {ref}{'' if ok else ': ' + why}")
        failed += not ok
    if failed:
        print(f"{failed} image(s) cannot be pulled anonymously", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
