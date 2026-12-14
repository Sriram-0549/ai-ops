import uuid

import jwt
import pytest

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    verify_password,
)


def test_argon2_password_hash_and_verify() -> None:
    hashed = hash_password("Str0ngPassw0rd!")
    assert hashed.startswith("$argon2id$")
    assert verify_password("Str0ngPassw0rd!", hashed) is True
    assert verify_password("WrongPassw0rd!", hashed) is False


def test_jwt_access_token_roundtrip_and_tamper_rejection() -> None:
    settings = Settings(
        nexus_env="test",
        nexus_jwt_secret_key="unit-test-jwt-secret-key-32-bytes-minimum",
    )
    user_id = uuid.uuid4()
    token, expires_in = create_access_token(user_id, settings)

    assert expires_in == settings.nexus_access_token_expire_minutes * 60
    decoded = decode_access_token(token, settings)
    assert decoded["sub"] == str(user_id)
    assert decoded["type"] == "access"

    with pytest.raises(jwt.PyJWTError):
        decode_access_token(token + "tampered", settings)


def test_refresh_token_hashing_is_deterministic_and_opaque() -> None:
    raw = generate_refresh_token()
    assert raw.startswith("nx_rt_")
    assert hash_token(raw) == hash_token(raw)
    assert hash_token(raw) != raw
