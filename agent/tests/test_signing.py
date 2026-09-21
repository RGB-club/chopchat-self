from kb_sync.signing import canonical_payload_bytes, verify_manifest_signature

from conftest import make_manifest_payload, sign_payload


def test_canonical_form_is_key_sorted_and_compact():
    a = canonical_payload_bytes({"b": 1, "a": 2})
    b = canonical_payload_bytes({"a": 2, "b": 1})
    assert a == b == b'{"a":2,"b":1}'


def test_valid_signature_verifies(keypair):
    pub, signing = keypair
    payload = make_manifest_payload()
    sig = sign_payload(payload, signing)
    assert verify_manifest_signature(payload, sig, pub)


def test_tampered_payload_fails(keypair):
    pub, signing = keypair
    payload = make_manifest_payload()
    sig = sign_payload(payload, signing)
    tampered = make_manifest_payload(file_sha256="f" * 64)
    assert not verify_manifest_signature(tampered, sig, pub)


def test_wrong_key_fails(keypair):
    pub, signing = keypair
    from nacl.signing import SigningKey

    other_key = SigningKey.generate()
    other_pub = other_key.verify_key.encode().hex()
    payload = make_manifest_payload()
    sig = sign_payload(payload, signing)
    assert not verify_manifest_signature(payload, sig, other_pub)


def test_garbage_signature_fails(keypair):
    pub, _signing = keypair
    payload = make_manifest_payload()
    assert not verify_manifest_signature(payload, "not-base64!!!", pub)
