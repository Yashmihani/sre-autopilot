from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.config import get_settings
from app.core.permissions import PERMISSIONS, ROLE_PERMISSIONS
from app.core.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_hash_and_verify():
    h = hash_password("Correct1Horse")
    assert h != "Correct1Horse"
    assert verify_password("Correct1Horse", h)
    assert not verify_password("correct1horse", h)


def test_hashes_are_salted():
    assert hash_password("Same1Password") != hash_password("Same1Password")


def test_overlong_password_rejected():
    with pytest.raises(ValueError):
        hash_password("a1" * 40)
    assert not verify_password("a1" * 40, hash_password("Short1Pass"))


def test_malformed_hash_does_not_raise():
    assert not verify_password("whatever1", "not-a-bcrypt-hash")


def test_token_roundtrip():
    token, expires_in = create_access_token(7, "operator")
    payload = decode_access_token(token)
    assert payload["sub"] == "7"
    assert payload["role"] == "operator"
    assert expires_in == get_settings().jwt_expire_minutes * 60


def test_expired_token_rejected():
    token, _ = create_access_token(1, "viewer", expires_minutes=-1)
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_spliced_signature_rejected():
    t1, _ = create_access_token(1, "viewer")
    t2, _ = create_access_token(2, "admin")
    forged = t1.rsplit(".", 1)[0] + "." + t2.rsplit(".", 1)[1]
    with pytest.raises(TokenError):
        decode_access_token(forged)


def test_wrong_secret_rejected():
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": "1", "iat": now, "exp": now + timedelta(minutes=5)}, "x" * 40, algorithm="HS256"
    )
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_alg_none_rejected():
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {"sub": "1", "iat": now, "exp": now + timedelta(minutes=5)}, None, algorithm="none"
    )
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_token_missing_required_claims_rejected():
    s = get_settings()
    token = jwt.encode({"role": "admin"}, s.jwt_secret, algorithm=s.jwt_algorithm)
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_role_permission_model():
    assert ROLE_PERMISSIONS["admin"] == frozenset(PERMISSIONS)
    assert "approve:remediation" not in ROLE_PERMISSIONS["viewer"]
    assert "approve:remediation" in ROLE_PERMISSIONS["operator"]
    assert "manage:users" not in ROLE_PERMISSIONS["operator"]
    assert ROLE_PERMISSIONS["viewer"] < ROLE_PERMISSIONS["operator"] < ROLE_PERMISSIONS["admin"]