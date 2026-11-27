"""Persistencia SQLite de usuarios, revocaciones y contadores de solicitudes."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


@dataclass(frozen=True)
class Account:
    """Registro interno de una cuenta."""

    id: str
    username: str
    password_hash: str


class AuthStore:
    """Abre una conexión independiente por operación y usa consultas parametrizadas."""

    def __init__(self, path: Path) -> None:
        self.path = path
        with self.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS throttle (
                    key TEXT PRIMARY KEY, window INTEGER NOT NULL, used INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS revoked (jti TEXT PRIMARY KEY, expires INTEGER NOT NULL);
                """
            )

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Garantiza el cierre y confirma o revierte cada transacción."""
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, username: str, password_hash: str) -> Account | None:
        """Registra la cuenta o informa que el identificador ya existe."""
        account = Account(str(uuid4()), username, password_hash)
        with self.connect() as db:
            result = db.execute(
                "INSERT INTO accounts VALUES (?, ?, ?) ON CONFLICT(username) DO NOTHING",
                (account.id, account.username, account.password_hash),
            )
            return account if result.rowcount else None

    def by_username(self, username: str) -> Account | None:
        """Busca por nombre canónico."""
        with self.connect() as db:
            row = db.execute("SELECT * FROM accounts WHERE username = ?", (username,)).fetchone()
        return Account(*row) if row else None

    def by_id(self, account_id: str) -> Account | None:
        """Busca por identificador de cuenta."""
        with self.connect() as db:
            row = db.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        return Account(*row) if row else None

    def revoke(self, token_id: str, expires: int, now: int) -> None:
        """Invalida un identificador hasta que haya expirado."""
        with self.connect() as db:
            db.execute("DELETE FROM revoked WHERE expires <= ?", (now,))
            db.execute(
                "INSERT OR IGNORE INTO revoked (jti, expires) VALUES (?, ?)", (token_id, expires)
            )

    def is_revoked(self, token_id: str) -> bool:
        """Comprueba si una sesión se cerró."""
        with self.connect() as db:
            return (
                db.execute("SELECT 1 FROM revoked WHERE jti = ?", (token_id,)).fetchone()
                is not None
            )

    def take(self, limits: tuple[tuple[str, int], ...], now: int, seconds: int) -> int:
        """Consume todas las cuotas de forma atómica o devuelve Retry-After."""
        window = now // seconds
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM throttle WHERE window < ?", (window,))
            for key, maximum in limits:
                row = db.execute("SELECT used FROM throttle WHERE key = ?", (key,)).fetchone()
                if row and row[0] >= maximum:
                    return (window + 1) * seconds - now
            db.executemany(
                "INSERT INTO throttle VALUES (?, ?, 1) "
                "ON CONFLICT(key) DO UPDATE SET used = used + 1",
                ((key, window) for key, _ in limits),
            )
        return 0
