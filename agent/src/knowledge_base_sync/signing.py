"""Ed25519 manifest signature verification.

The publisher signs the canonical JSON of the manifest payload with its
private key; the agent verifies with the matching public key (hex). The
platform keys are built into the agent (config.BUILTIN_MANIFEST_VERIFY_KEYS);
MANIFEST_VERIFY_KEY overrides them with one or more comma-separated keys.
Unsigned or badly signed manifests are always refused.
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


def verify_with_any_key(payload: dict, signature_b64: str, public_keys_csv: str) -> bool:
    """True if any of the comma-separated public keys verifies the signature
    (old + new key during a signing-key rotation)."""
    return any(
        verify_manifest_signature(payload, signature_b64, key.strip())
        for key in public_keys_csv.split(",") if key.strip()
    )


def verify_bytes_signature(message: bytes, signature_b64: str, public_key_hex: str) -> bool:
    """True if signature_b64 is a valid Ed25519 signature over ``message``.

    Detached signatures over the exact bytes — the gateway's filter bundle
    (``X-Filter-Signature``), as opposed to the manifest's canonical JSON."""
    try:
        signature = base64.b64decode(signature_b64, validate=True)
        VerifyKey(bytes.fromhex(public_key_hex)).verify(message, signature)
        return True
    except (BadSignatureError, ValueError, TypeError, binascii.Error):
        return False


def verify_bytes_with_any_key(message: bytes, signature_b64: str, public_keys_csv: str) -> bool:
    """True if any of the comma-separated public keys verifies ``message``."""
    return any(
        verify_bytes_signature(message, signature_b64, key.strip())
        for key in public_keys_csv.split(",") if key.strip()
    )
