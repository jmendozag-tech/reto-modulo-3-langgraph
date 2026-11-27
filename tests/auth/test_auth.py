"""Pruebas de aceptación independientes y casos que puede seleccionar el tester."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient

from authapp.api import MAX_BODY, create_app, from_env
from authapp.policy import ACCOUNT_LIMIT, IP_LIMIT, TOKEN_TTL, WINDOW_SECONDS
from authapp.security import AUDIENCE, ISSUER, hash_password
from authapp.store import AuthStore


def client_at(directory: Path, secret=None, now=lambda: 100.0) -> TestClient:
    return TestClient(create_app(directory / "test.sqlite", secret or token_urlsafe(32), clock=now))


def account(user="alice_01") -> dict[str, str]:
    return {"username": user, "password": token_urlsafe(32)}


def login(client: TestClient, payload) -> dict[str, str]:
    response = client.post("/auth/login", json=payload)
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def login_case(path: Path) -> None:
    secret = token_urlsafe(32)
    with client_at(path, secret) as client:
        payload = account("ALICE_01")
        registered = client.post("/auth/register", json=payload)
        assert registered.status_code == 201
        assert set(registered.json()) == {"id", "username"}
        assert registered.json()["username"] == "alice_01"
        assert registered.headers["cache-control"] == "no-store"
        stored = AuthStore(path / "test.sqlite").by_username("alice_01")
        assert stored and stored.password_hash.startswith("$argon2id$")
        assert stored.password_hash != payload["password"]
        headers = login(client, payload)
        me = client.get("/auth/me", headers=headers)
        assert me.json() == registered.json()
        assert me.headers["x-content-type-options"] == "nosniff"
        claims = jwt.decode(
            headers["Authorization"][7:],
            secret,
            algorithms=["HS256"],
            audience=AUDIENCE,
            issuer=ISSUER,
        )
        assert claims["sub"] == registered.json()["id"]
        assert claims["exp"] - claims["iat"] == TOKEN_TTL
        paths = client.get("/openapi.json").json()["paths"]
        assert paths["/auth/me"]["get"]["security"] == [{"HTTPBearer": []}]
        assert paths["/auth/logout"]["post"]["security"] == [{"HTTPBearer": []}]


def revocation_case(path: Path) -> None:
    secret, payload = token_urlsafe(32), account()
    with client_at(path, secret) as client:
        assert client.post("/auth/register", json=payload).status_code == 201
        first, second = login(client, payload), login(client, payload)
        assert first != second
        assert client.post("/auth/logout", headers=first).status_code == 204
    with client_at(path, secret) as client:
        assert client.get("/auth/me", headers=first).status_code == 401
        assert client.get("/auth/me", headers=second).status_code == 200


def invalid_case(path: Path) -> None:
    with client_at(path) as client:
        payload = account()
        bad_values = [
            account("texto <etiqueta>"),
            account("nombre'"),
            {**payload, "password": "short"},
            {**payload, "role": "admin"},
            {**payload, "username": 999},
        ]
        for value in bad_values:
            response = client.post("/auth/register", json=value)
            assert response.status_code == 422
            assert response.json() == {"detail": "Solicitud inválida"}
            assert response.headers["content-type"].startswith("application/json")
        large = client.post("/auth/register", content=b" " * (MAX_BODY + 1))
        assert large.status_code == 413
        assert client.post("/auth/register", json=payload).status_code == 201
        assert client.post("/auth/register", json=payload).status_code == 409
        assert client.get("/health").json() == {"status": "ok"}


def expired_case(path: Path) -> None:
    secret = token_urlsafe(32)
    with client_at(path, secret) as client:
        payload = account()
        created = client.post("/auth/register", json=payload).json()
        now = datetime.now(UTC)
        claims = {
            "sub": created["id"],
            "jti": str(uuid4()),
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now - timedelta(minutes=2),
            "nbf": now - timedelta(minutes=2),
            "exp": now - timedelta(minutes=1),
        }
        jwt_variants = [
            (claims, secret),
            ({**claims, "exp": now + timedelta(minutes=1)}, token_urlsafe(32)),
            ({**claims, "exp": now + timedelta(minutes=1), "aud": "another-api"}, secret),
            ({**claims, "exp": now + timedelta(minutes=1), "iss": "another-issuer"}, secret),
            ({**claims, "exp": now + timedelta(minutes=1), "jti": "invalid-uuid"}, secret),
            ({**claims, "exp": now + timedelta(minutes=1), "sub": str(uuid4())}, secret),
        ]
        for body, signing_key in jwt_variants:
            value = jwt.encode(body, signing_key, algorithm="HS256")
            response = client.get("/auth/me", headers={"Authorization": f"Bearer {value}"})
            assert response.status_code == 401
            assert response.headers["www-authenticate"] == "Bearer"
        assert client.get("/auth/me").status_code == 401


def throttle_case(path: Path) -> None:
    clock = [10]
    payload = account()
    with client_at(path, now=lambda: clock[0]) as client:
        for _ in range(ACCOUNT_LIMIT):
            assert client.post("/auth/login", json=payload).status_code == 401
        response = client.post("/auth/login", json=payload)
        assert response.status_code == 429
        assert int(response.headers["retry-after"]) == WINDOW_SECONDS - clock[0]
        # Cambiar de cuenta no permite superar el límite común de origen.
        for i in range(IP_LIMIT - ACCOUNT_LIMIT):
            assert client.post("/auth/login", json=account(f"alice_{i + 20}")).status_code == 401
        assert client.post("/auth/login", json=account("last_01")).status_code == 429
        clock[0] += WINDOW_SECONDS
        assert client.post("/auth/login", json=payload).status_code == 401


def audit_case(path: Path) -> None:
    records = []
    import logging

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("m3.auth")
    handler = Capture()
    before = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        with client_at(path) as client:
            payload = account()
            missing = client.post("/auth/login", json=payload)
            assert client.post("/auth/register", json=payload).status_code == 201
            wrong = client.post("/auth/login", json={**payload, "password": token_urlsafe(32)})
            assert (missing.status_code, missing.json()) == (wrong.status_code, wrong.json())
            headers = login(client, payload)
            assert client.post("/auth/logout", headers=headers).status_code == 204
        assert "event=login_rejected" in records
        assert "event=login_accepted" in records
        assert "event=session_revoked" in records
        assert all(
            not any(x in log for x in (*payload.values(), *headers.values())) for log in records
        )
    finally:
        logger.removeHandler(handler)
        logger.setLevel(before)


EXERCISES = {
    "login": login_case,
    "revocation": revocation_case,
    "invalid_input": invalid_case,
    "expired_token": expired_case,
    "throttle": throttle_case,
    "audit": audit_case,
}


@pytest.mark.parametrize("case", EXERCISES)
def test_acceptance(case, tmp_path):
    EXERCISES[case](tmp_path)


def test_hash_uses_unique_salt():
    sample = token_urlsafe(32)
    assert hash_password(sample) != hash_password(sample)


def test_startup_requires_secret_and_supports_explicit_settings(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="32 bytes"):
        create_app(tmp_path / "test.sqlite", "short")
    monkeypatch.setenv("M3_JWT_SECRET", token_urlsafe(32))
    monkeypatch.setenv("M3_AUTH_DB", str(tmp_path / "factory.sqlite"))
    assert from_env().title == "Reto M3 Auth"


def test_rate_limit_is_atomic_across_threads(tmp_path):
    store = AuthStore(tmp_path / "atomic.sqlite")
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: store.take((("scope", 3),), 30, 60), range(10)))
    assert results.count(0) == 3
    assert results.count(30) == 7
