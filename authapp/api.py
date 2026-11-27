"""API de autenticación con registro, ingreso, perfil y cierre de sesión."""

import logging
import os
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from time import time
from typing import Annotated

import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from starlette.types import ASGIApp, Receive, Scope, Send

from authapp.policy import ACCOUNT_LIMIT, IP_LIMIT, MIN_PASSWORD, WINDOW_SECONDS
from authapp.security import hash_password, issue_token, read_token, verify_password
from authapp.store import Account, AuthStore

LOGGER = logging.getLogger("m3.auth")
MAX_BODY = 4096
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]
Username = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[a-zA-Z0-9_]{3,32}$")
]


class LoginInput(BaseModel):
    """Formato esperado de la solicitud de ingreso."""

    model_config = ConfigDict(extra="forbid", strict=True)
    username: Username
    password: SecretStr = Field(min_length=1, max_length=128)


class RegisterInput(LoginInput):
    """Añade la longitud mínima de contraseña para cuentas nuevas."""

    password: SecretStr = Field(min_length=MIN_PASSWORD, max_length=128)


class Profile(BaseModel):
    """Vista pública de una cuenta sin credenciales."""

    id: str
    username: str


class TokenOutput(BaseModel):
    """Respuesta de ingreso autenticado."""

    access_token: str
    token_type: str = "bearer"  # noqa: S105 - formato de autorización, no credencial


class RequestLimit:
    """Limita cuerpos en registro e ingreso incluso sin encabezado Content-Length."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"]
            not in {
                "/auth/register",
                "/auth/login",
            }
        ):
            await self.app(scope, receive, send)
            return
        body = bytearray()
        while True:
            chunk = await receive()
            if chunk["type"] == "http.disconnect":
                return
            part = chunk.get("body", b"")
            if len(body) + len(part) > MAX_BODY:
                response = JSONResponse({"detail": "Solicitud demasiado grande"}, status_code=413)
                await response(scope, receive, send)
                return
            body.extend(part)
            if not chunk.get("more_body", False):
                break

        async def replay():
            message = {"type": "http.request", "body": bytes(body), "more_body": False}
            body.clear()
            return message

        await self.app(scope, replay, send)


def denied() -> HTTPException:
    """Normaliza el rechazo de credenciales y tokens."""
    return HTTPException(401, "Credenciales inválidas", headers={"WWW-Authenticate": "Bearer"})


def profile(account: Account) -> Profile:
    """Expone únicamente los campos autorizados del registro."""
    return Profile(id=account.id, username=account.username)


def create_app(
    db_path: Path,
    secret: str,
    *,
    clock: Callable[[], float] = time,
) -> FastAPI:
    """Construye la API con almacenamiento y clave suministrados por el operador."""
    if len(secret.encode("utf-8")) < 32:
        raise ValueError("La clave de firma requiere al menos 32 bytes aleatorios")
    store = AuthStore(db_path)
    app = FastAPI(title="Reto M3 Auth")
    app.add_middleware(RequestLimit)

    @app.middleware("http")
    async def protect_response(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/auth/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(_request: Request, _error: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "Solicitud inválida"}, status_code=422)

    def throttle(request: Request, path: str, username: str | None = None) -> None:
        host = request.client.host if request.client else "unknown"
        ip_key = sha256(host.encode()).hexdigest()
        limits = ((f"{path}:ip:{ip_key}", IP_LIMIT),)
        if username is not None:
            account_key = sha256(username.encode()).hexdigest()
            limits += ((f"{path}:account:{account_key}", ACCOUNT_LIMIT),)
        retry = store.take(limits, int(clock()), WINDOW_SECONDS)
        if retry:
            LOGGER.warning("event=rate_limited")
            raise HTTPException(429, "Demasiadas solicitudes", headers={"Retry-After": str(retry)})

    def active_session(credentials: Bearer) -> tuple[Account, str, int]:
        if credentials is None or not 1 <= len(credentials.credentials) <= 2048:
            raise denied()
        try:
            account_id, token_id, expiry = read_token(credentials.credentials, secret)
        except jwt.InvalidTokenError as error:
            raise denied() from error
        account = store.by_id(account_id)
        if account is None or store.is_revoked(token_id):
            raise denied()
        return account, token_id, expiry

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/auth/register", status_code=201)
    def register(payload: RegisterInput, request: Request) -> Profile:
        throttle(request, "register")
        account = store.create(payload.username, hash_password(payload.password.get_secret_value()))
        if account is None:
            raise HTTPException(409, "No se pudo registrar la cuenta")
        LOGGER.info("event=account_created")
        return profile(account)

    @app.post("/auth/login")
    def login(payload: LoginInput, request: Request) -> TokenOutput:
        throttle(request, "login", payload.username)
        account = store.by_username(payload.username)
        valid = verify_password(
            payload.password.get_secret_value(), account.password_hash if account else None
        )
        if not valid or account is None:
            LOGGER.warning("event=login_rejected")
            raise denied()
        LOGGER.info("event=login_accepted")
        return TokenOutput(access_token=issue_token(account.id, secret))

    @app.get("/auth/me")
    def me(credentials: Bearer) -> Profile:
        account, _, _ = active_session(credentials)
        return profile(account)

    @app.post("/auth/logout", status_code=204)
    def logout(credentials: Bearer) -> Response:
        _, token_id, expires = active_session(credentials)
        store.revoke(token_id, expires, int(clock()))
        LOGGER.info("event=session_revoked")
        return Response(status_code=204)

    return app


def from_env() -> FastAPI:
    """Carga la clave fuera del código y la base en un directorio local."""
    return create_app(Path(os.getenv("M3_AUTH_DB", "auth.sqlite")), os.environ["M3_JWT_SECRET"])
