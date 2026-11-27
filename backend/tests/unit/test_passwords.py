from app.core.passwords import hash_password, needs_rehash, verify_password


def test_hash_verifies_and_is_salted() -> None:
    first = hash_password("correct horse battery staple")
    second = hash_password("correct horse battery staple")

    assert first != second
    assert first.startswith("$argon2id$")
    assert verify_password("correct horse battery staple", first)
    assert not needs_rehash(first)


def test_wrong_password_is_rejected() -> None:
    assert not verify_password("wrong", hash_password("right"))


def test_malformed_hash_is_treated_as_mismatch() -> None:
    assert not verify_password("anything", "not-a-real-hash")
    assert not verify_password("anything", "")
