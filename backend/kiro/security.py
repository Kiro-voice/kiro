"""Request-level security: shop token auth, rate limiting, input bounds."""

from __future__ import annotations

import hmac
import threading
import time
from collections import defaultdict

from fastapi import HTTPException, Request

from .config import settings

MAX_TEXT_CHARS = 500


def check_token(token: str | None) -> None:
    if not token or not hmac.compare_digest(token.encode(), settings.shop_token.encode()):
        raise HTTPException(status_code=401, detail="invalid shop token")


def bearer(request: Request) -> None:
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else None
    check_token(token)


class RateLimiter:
    """Token bucket per client IP. A busy counter produces ~1 turn/s; 5/s sustained is abuse."""

    def __init__(self, rate_per_s: float = 5.0, burst: int = 30):
        self.rate, self.burst = rate_per_s, burst
        self._buckets: dict[str, tuple[float, float]] = defaultdict(lambda: (float(burst), time.monotonic()))
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        with self._lock:
            tokens, last = self._buckets[key]
            now = time.monotonic()
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens < 1:
                raise HTTPException(status_code=429, detail="slow down")
            self._buckets[key] = (tokens - 1, now)


limiter = RateLimiter()


def rate_limit(request: Request) -> None:
    limiter.check(request.client.host if request.client else "unknown")
