"""Login for the one seeded demo user, short-lived JWTs and per-key rate limits."""

from __future__ import annotations

import hmac
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import jwt

MIN_SECRET_CHARS = 32
MIN_PASSWORD_CHARS = 12
ALGORITHM = "HS256"
ISSUER = "copilot-gateway"


@dataclass(frozen=True)
class AuthConfig:
    secret: str
    password: str
    username: str = "demo"
    ttl_s: int = 3600

    def __post_init__(self) -> None:
        if len(self.secret) < MIN_SECRET_CHARS:
            raise ValueError(f"COP_JWT_SECRET needs at least {MIN_SECRET_CHARS} characters")
        if len(self.password) < MIN_PASSWORD_CHARS:
            raise ValueError(f"COP_DEMO_PASSWORD needs at least {MIN_PASSWORD_CHARS} characters")

    def login(self, username: str, password: str) -> str | None:
        """A token, or None. Both fields are always compared, so timing does not tell which."""
        user_ok = hmac.compare_digest(username.encode(), self.username.encode())
        password_ok = hmac.compare_digest(password.encode(), self.password.encode())
        if not (user_ok and password_ok):
            return None
        now = int(time.time())
        claims = {"sub": self.username, "iss": ISSUER, "iat": now, "exp": now + self.ttl_s}
        return jwt.encode(claims, self.secret, algorithm=ALGORITHM)

    def user(self, token: str) -> str | None:
        """The token's user, or None if it is forged, expired or not ours."""
        try:
            claims = jwt.decode(
                token,
                self.secret,
                algorithms=[ALGORITHM],
                issuer=ISSUER,
                options={"require": ["exp", "sub", "iss"]},
            )
        except jwt.InvalidTokenError:
            return None
        return self.username if claims["sub"] == self.username else None


class RateLimit:
    """At most ``limit`` events per key in any ``window_s`` seconds (one process, in memory)."""

    def __init__(
        self, limit: int, window_s: float = 60.0, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.limit, self.window_s, self.clock = limit, window_s, clock
        self._seen: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = self.clock()
        seen = self._seen.setdefault(key, deque())
        while seen and now - seen[0] >= self.window_s:
            seen.popleft()
        if len(seen) >= self.limit:
            return False
        seen.append(now)
        return True
