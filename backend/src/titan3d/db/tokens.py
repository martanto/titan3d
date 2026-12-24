"""Access tokens: created and renewed here, stored only as SHA-256 hashes.

A renewed token does not end at once. It works until its replacement is first used,
and one day longer, so a client never locks itself out when an answer is lost.
"""

import secrets
from typing import Any
from hashlib import sha256
from datetime import UTC, datetime, timedelta
from dataclasses import fields, dataclass

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from titan3d.db.schema import tokens
from titan3d.db.database import Database


TTL_DAYS = 90
MAX_TTL_DAYS = 3650
OVERLAP = timedelta(days=1)
_USE_RECORDED_EVERY = timedelta(hours=1)


class TokenError(ValueError):
    """The requested change is not possible; the message says why."""


@dataclass
class TokenRecord:
    """A token without its secret."""

    id: int
    name: str
    ttl_days: int
    created_at: str
    expires_at: str
    last_used_at: str | None
    replaces: int | None

    @property
    def expired(self) -> bool:
        return self.expires_at <= _iso(_now())


_COLUMNS = [tokens.c[f.name] for f in fields(TokenRecord)]


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    # One format everywhere, so that stored times compare as text.
    return moment.isoformat(timespec="seconds")


def _hash(token: str) -> str:
    # A random 256-bit token needs no slow password hash.
    return sha256(token.encode()).hexdigest()


class TokenRepository:
    """Create, check, renew and revoke tokens."""

    def __init__(self, database: Database):
        self.database = database

    @staticmethod
    def _select(c: Connection, *where: Any, lock: bool = False) -> list[TokenRecord]:
        query = sa.select(*_COLUMNS).where(*where).order_by(tokens.c.id)
        rows = c.execute(query.with_for_update() if lock else query).mappings()
        return [TokenRecord(**row) for row in rows]

    @staticmethod
    def _insert(
        c: Connection, name: str, ttl_days: int, replaces: int | None = None
    ) -> tuple[str, TokenRecord]:
        token = f"titan3d_{secrets.token_urlsafe(32)}"
        now = _now()
        c.execute(
            tokens.insert().values(
                name=name,
                token_hash=_hash(token),
                ttl_days=ttl_days,
                created_at=_iso(now),
                expires_at=_iso(now + timedelta(days=ttl_days)),
                replaces=replaces,
            )
        )
        found = TokenRepository._select(c, tokens.c.token_hash == _hash(token))
        return token, found[0]

    def list(self) -> list[TokenRecord]:
        with self.database.read() as c:
            return self._select(c)

    def create(self, name: str, ttl_days: int = TTL_DAYS) -> tuple[str, TokenRecord]:
        """New token under a name that no valid token uses."""
        with self.database.write() as c:
            old = self._select(c, tokens.c.name == name, lock=True)
            if any(not t.expired for t in old):
                raise TokenError(
                    f"'{name}' already has a valid token. Use 'token refresh {name}' "
                    f"to replace it, or 'token revoke {name}' first."
                )
            c.execute(tokens.delete().where(tokens.c.name == name))
            return self._insert(c, name, ttl_days)

    def authenticate(self, token: str) -> TokenRecord | None:
        """The valid token with this secret. Its first use ends the one it replaces."""
        now = _now()
        with self.database.read() as c:
            found = self._select(c, tokens.c.token_hash == _hash(token))
        if not found or found[0].expired:
            return None
        rec = found[0]
        first = rec.last_used_at is None
        if first or (rec.last_used_at or "") < _iso(now - _USE_RECORDED_EVERY):
            with self.database.write() as c:
                used = c.execute(
                    tokens.update()
                    .where(tokens.c.id == rec.id)
                    .values(last_used_at=_iso(now))
                )
                if not used.rowcount:  # revoked or cancelled in the meantime
                    return None
                if first and rec.replaces is not None:
                    end = _iso(now + OVERLAP)
                    c.execute(
                        tokens.update()
                        .where(tokens.c.id == rec.replaces, tokens.c.expires_at > end)
                        .values(expires_at=end)
                    )
        return rec

    def renew(self, rec: TokenRecord) -> tuple[str, TokenRecord]:
        """Replacement with the same lifetime, asked for by the holder of a token."""
        with self.database.write() as c:
            return self._replace(c, rec.name, rec.id, rec.ttl_days)

    def refresh(self, name: str, ttl_days: int = TTL_DAYS) -> tuple[str, TokenRecord]:
        """Replacement made by an administrator, also for an expired token."""
        with self.database.write() as c:
            # The newest one in use: a replacement that was never used does not count.
            used = [
                t
                for t in self._select(c, tokens.c.name == name)
                if t.replaces is None or t.last_used_at is not None
            ]
            if not used:
                raise TokenError(f"There is no token '{name}'.")
            return self._replace(c, name, used[-1].id, ttl_days)

    def _replace(
        self, c: Connection, name: str, token_id: int, ttl_days: int
    ) -> tuple[str, TokenRecord]:
        same = self._select(c, tokens.c.name == name, lock=True)
        if token_id not in {t.id for t in same}:
            raise TokenError("The token was revoked.")
        if any(t.replaces == token_id and t.last_used_at for t in same):
            raise TokenError(
                "This token was already replaced, and its replacement is in use."
            )
        obsolete = [
            t.id
            for t in same
            if t.replaces == token_id or (t.expired and t.id != token_id)
        ]
        c.execute(tokens.delete().where(tokens.c.id.in_(obsolete)))
        return self._insert(c, name, ttl_days, replaces=token_id)

    def revoke(self, name: str) -> int:
        """End every token of this name now; returns how many there were."""
        with self.database.write() as c:
            return c.execute(tokens.delete().where(tokens.c.name == name)).rowcount

    def any_valid(self) -> bool:
        return any(not t.expired for t in self.list())
