"""Security headers, API rate limiting and request metrics."""

from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.security import SlidingWindowLimiter

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
EXEMPT = ("/api/v1/health", "/metrics")


class RedisWindowLimiter:
    """Fixed one-window counter in Redis, so the limit holds across API workers."""

    def __init__(self, url: str, max_attempts: int, window_seconds: int, prefix: str) -> None:
        import redis

        self._redis = redis.from_url(url)
        self.max_attempts, self.window_seconds, self.prefix = max_attempts, window_seconds, prefix

    def allow(self, key: str) -> bool:
        bucket = f"{self.prefix}:{key}:{int(time.time() // self.window_seconds)}"
        try:
            count = self._redis.incr(bucket)
            if count == 1:
                self._redis.expire(bucket, self.window_seconds)
            return count <= self.max_attempts
        except Exception:  # noqa: BLE001 - fail open: Redis trouble must not lock users out
            return True

    def reset(self) -> None:
        return None


def build_limiter(redis_url: str | None, max_attempts: int, window_seconds: int, prefix: str):  # type: ignore[no-untyped-def]
    if redis_url:
        return RedisWindowLimiter(redis_url, max_attempts, window_seconds, prefix)
    return SlidingWindowLimiter(max_attempts, window_seconds)


class Metrics:
    """Minimal Prometheus-style counters kept in process."""

    BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)

    def __init__(self) -> None:
        self._lock = Lock()
        self.requests: dict[tuple[str, str], int] = defaultdict(int)
        self.latency_buckets = [0] * (len(self.BUCKETS) + 1)
        self.latency_sum = 0.0
        self.latency_count = 0

    def observe(self, method: str, status: int, seconds: float) -> None:
        with self._lock:
            self.requests[(method, f"{status // 100}xx")] += 1
            self.latency_sum += seconds
            self.latency_count += 1
            for i, bound in enumerate(self.BUCKETS):
                if seconds <= bound:
                    self.latency_buckets[i] += 1
            self.latency_buckets[-1] += 1

    def render(self, gauges: dict[str, float]) -> str:
        lines = ["# TYPE maintainx_http_requests_total counter"]
        with self._lock:
            for (method, status), count in sorted(self.requests.items()):
                lines.append(f'maintainx_http_requests_total{{method="{method}",status="{status}"}} {count}')
            lines.append("# TYPE maintainx_http_request_duration_seconds histogram")
            for bound, count in zip((*map(str, self.BUCKETS), "+Inf"), self.latency_buckets, strict=True):
                lines.append(f'maintainx_http_request_duration_seconds_bucket{{le="{bound}"}} {count}')
            lines.append(f"maintainx_http_request_duration_seconds_sum {self.latency_sum:.4f}")
            lines.append(f"maintainx_http_request_duration_seconds_count {self.latency_count}")
        for name, value in gauges.items():
            lines += [f"# TYPE {name} gauge", f"{name} {value}"]
        return "\n".join(lines) + "\n"


class SecurityAndLimitsMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limiter, metrics: Metrics) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self.limiter = limiter
        self.metrics = metrics

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        started = time.perf_counter()
        path = request.url.path
        if path.startswith("/api/") and not path.startswith(EXEMPT):
            client = request.client.host if request.client else "unknown"
            if not self.limiter.allow(client):
                response: Response = JSONResponse(
                    {"error": {"code": "rate_limited", "message": "Too many requests. Slow down and try again shortly."}},
                    status_code=429, headers={"Retry-After": "60"})
                self.metrics.observe(request.method, 429, time.perf_counter() - started)
                return response
        response = await call_next(request)
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        self.metrics.observe(request.method, response.status_code, time.perf_counter() - started)
        return response
