import logging
import threading
import time
from collections import defaultdict

from redis.asyncio import Redis
from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings


logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "connect-src 'self'"
        )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    _limits = {
        "/api/auth/login": (10, 60),
        "/api/auth/register": (5, 60),
    }

    def __init__(self, app):
        super().__init__(app)
        self._redis = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=0.2,
            socket_timeout=0.2,
        )
        self._redis_available = True
        self._memory = defaultdict(list)
        self._lock = threading.Lock()

    def _limit_for(self, request):
        limit, window = self._limits.get(request.url.path, (0, 0))
        if settings.app_env.strip().lower() not in {"prod", "production"}:
            limit *= 10
        return limit, window

    async def _redis_count(self, key: str, window: int) -> int:
        count = await self._redis.incr(key)
        if count == 1:
            await self._redis.expire(key, window)
        return int(count)

    def _memory_count(self, key: str, window: int) -> int:
        now = time.monotonic()
        cutoff = now - window
        with self._lock:
            entries = [timestamp for timestamp in self._memory[key] if timestamp > cutoff]
            entries.append(now)
            self._memory[key] = entries
            return len(entries)

    async def dispatch(self, request, call_next):
        limit, window = self._limit_for(request)
        if request.method != "POST" or limit == 0:
            return await call_next(request)

        ip_address = request.client.host if request.client else "unknown"
        key = f"rate:{request.url.path}:{ip_address}"
        try:
            if self._redis_available:
                count = await self._redis_count(key, window)
            else:
                count = self._memory_count(key, window)
        except Exception as error:
            if self._redis_available:
                self._redis_available = False
                logger.warning(
                    "Redis rate limiter unavailable; using process-local fallback: %s",
                    error,
                )
            count = self._memory_count(key, window)

        if count > limit:
            from starlette.responses import JSONResponse

            return JSONResponse(
                {"detail": "Too many attempts. Please try again later."},
                status_code=429,
                headers={"Retry-After": str(window)},
            )
        return await call_next(request)
