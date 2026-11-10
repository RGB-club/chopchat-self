from knowledge_base_sync.signing import canonical_payload_bytes, verify_manifest_signature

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


def test_any_key_of_a_rotation_list_verifies():
    from nacl.signing import SigningKey

    from knowledge_base_sync.signing import verify_with_any_key

    old, new = SigningKey.generate(), SigningKey.generate()
    payload = {"version": "2026-10-24T00:00:00Z"}
    import base64

    sig = base64.b64encode(new.sign(canonical_payload_bytes(payload)).signature).decode()
    keys = f"{old.verify_key.encode().hex()},{new.verify_key.encode().hex()}"
    assert verify_with_any_key(payload, sig, keys)
    assert not verify_with_any_key(payload, sig, old.verify_key.encode().hex())


def test_bytes_signature_verifies_detached_bytes():
    import base64

    from nacl.signing import SigningKey

    from knowledge_base_sync.signing import verify_bytes_signature, verify_bytes_with_any_key

    signing = SigningKey.generate()
    message = b"version: 1.0.0\nfile_handler: true\n"   # a served filter bundle
    signature = base64.b64encode(signing.sign(message).signature).decode()
    pub = signing.verify_key.encode().hex()
    assert verify_bytes_signature(message, signature, pub)
    assert not verify_bytes_signature(message + b"\n", signature, pub)   # tampered bytes
    assert not verify_bytes_signature(message, "not-base64!!!", pub)
    other = SigningKey.generate().verify_key.encode().hex()
    assert not verify_bytes_signature(message, signature, other)
    assert verify_bytes_with_any_key(message, signature, f"{other},{pub}")
