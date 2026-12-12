"""Tiny in-process failure limiter (single-instance deployments)."""

import time


class FailureLimiter:
    def __init__(self, max_failures: int = 5, window_seconds: int = 300) -> None:
        self.max_failures = max_failures
        self.window = window_seconds
        self._failures: dict[str, list[float]] = {}

    def _prune(self, key: str, now: float) -> list[float]:
        recent = [t for t in self._failures.get(key, []) if now - t < self.window]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def retry_after(self, key: str) -> int:
        """Seconds until the key may try again; 0 if it is not blocked."""
        now = time.monotonic()
        recent = self._prune(key, now)
        if len(recent) >= self.max_failures:
            return max(1, int(self.window - (now - recent[0])))
        return 0

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        if len(self._failures) > 10_000:  # bound memory
            for k in list(self._failures):
                self._prune(k, now)
        self._failures.setdefault(key, []).append(now)

    def reset(self, key: str | None = None) -> None:
        if key is None:
            self._failures.clear()
        else:
            self._failures.pop(key, None)


login_limiter = FailureLimiter()