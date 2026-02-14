from app.core.security import create_access_token, decode_access_token, hash_password, verify_password


def test_password_hash_roundtrip() -> None:
    password = "secret123!"
    password_hash = hash_password(password)
    assert verify_password(password, password_hash)
    assert not verify_password("wrong", password_hash)


def test_access_token_roundtrip() -> None:
    token = create_access_token("admin")
    assert decode_access_token(token) == "admin"
