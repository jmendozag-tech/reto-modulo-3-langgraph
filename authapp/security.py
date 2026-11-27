"""Hash de contraseñas, emisión de JWT y validación de sus claims."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash

from authapp.policy import TOKEN_TTL

ALGORITHM = "HS256"
ISSUER = "m3-auth"
AUDIENCE = "m3-api"
HASHER = PasswordHash.recommended()
DUMMY_HASH = HASHER.hash(uuid4().hex)


def hash_password(password: str) -> str:
    """Calcula un hash Argon2id con sal aleatoria."""
    return HASHER.hash(password)


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Comprueba la contraseña y realiza un hash incluso para un usuario desconocido."""
    matched = HASHER.verify(password, stored_hash or DUMMY_HASH)
    return matched and stored_hash is not None


def issue_token(account_id: str, secret: str) -> str:
    """Emite un token de acceso de duración limitada."""
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": account_id,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "nbf": now,
            "exp": now + timedelta(seconds=TOKEN_TTL),
            "jti": str(uuid4()),
        },
        secret,
        algorithm=ALGORITHM,
    )


def read_token(token: str, secret: str) -> tuple[str, str, int]:
    """Valida el token y devuelve el identificador de cuenta, el JWT ID y su caducidad."""
    claims = jwt.decode(
        token,
        secret,
        algorithms=[ALGORITHM],
        audience=AUDIENCE,
        issuer=ISSUER,
        options={"require": ["sub", "exp", "iat", "nbf", "jti", "aud", "iss"]},
    )
    try:
        account_id = str(UUID(claims["sub"]))
        token_id = str(UUID(claims["jti"]))
    except (ValueError, TypeError, AttributeError) as error:
        raise jwt.InvalidTokenError("Identificador inválido") from error
    return account_id, token_id, int(claims["exp"])
