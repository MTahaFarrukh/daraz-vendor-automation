import time
from collections import defaultdict

from app.core.errors import RateLimitError


class LoginRateLimiter:
    def __init__(self, max_attempts: int = 5, window_seconds: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._attempts: dict[str, list[float]] = defaultdict(list)

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        attempts = [timestamp for timestamp in self._attempts[key] if timestamp >= cutoff]
        self._attempts[key] = attempts
        if len(attempts) >= self.max_attempts:
            raise RateLimitError("Too many login attempts. Try again later.")

    def record_failure(self, key: str) -> None:
        self._attempts[key].append(time.monotonic())

    def reset(self, key: str) -> None:
        self._attempts.pop(key, None)


login_rate_limiter = LoginRateLimiter()
