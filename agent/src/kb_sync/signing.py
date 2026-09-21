"""Ed25519 manifest signature verification.

The publisher signs the canonical JSON of the manifest payload with its
private key; the agent verifies with the matching public key (hex), either
bundled via MANIFEST_VERIFY_KEY or documented per platform.

While MANIFEST_VERIFY_KEY is unset, the synchroniser runs in warn-only mode:
signatures are not verified and a warning is logged. Set the key in .env to
enforce integrity.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

logger = logging.getLogger(__name__)


def canonical_payload_bytes(payload: dict) -> bytes:
    """Canonical JSON encoding the publisher signs over."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def verify_manifest_signature(payload: dict, signature_b64: str, public_key_hex: str) -> bool:
    """True if signature_b64 is a valid Ed25519 signature over the payload."""
    try:
        message = canonical_payload_bytes(payload)
        signature = base64.b64decode(signature_b64, validate=True)
        key = VerifyKey(bytes.fromhex(public_key_hex))
        key.verify(message, signature)
        return True
    except (BadSignatureError, ValueError, TypeError, binascii.Error):
        return False
