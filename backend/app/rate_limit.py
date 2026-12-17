import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from typing import Deque, Dict, Optional

from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    """
    Thread-safe rate limiter with:
    - Sliding-window per-bucket IP limits
    - Automatic temporary IP ban after repeated rate-limit / auth abuse
    - Per-IP concurrency tracking for expensive operations (uploads, ZIPs)
    """

    def __init__(self) -> None:
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._strikes: Dict[str, Deque[float]] = defaultdict(deque)
        self._banned_until: Dict[str, float] = {}
        self._inflight: Dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    def _is_banned_locked(self, ip: str, now: float) -> int:
        until = self._banned_until.get(ip, 0.0)
        if until > now:
            return max(1, int(until - now) + 1)
        if ip in self._banned_until:
            del self._banned_until[ip]
        return 0

    def record_strike(self, ip: str, threshold: int = 8, window_seconds: int = 120, ban_seconds: int = 300) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._strikes[ip]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            dq.append(now)
            if len(dq) >= threshold:
                self._banned_until[ip] = now + ban_seconds
                dq.clear()

    def check(self, key: str, limit: int, window_seconds: int, ip_for_ban: Optional[str] = None) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            if ip_for_ban:
                ban_remaining = self._is_banned_locked(ip_for_ban, now)
                if ban_remaining > 0:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Too many failed or abusive requests. Temporarily blocked.",
                        headers={"Retry-After": str(ban_remaining)},
                    )

            dq = self._hits[key]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(dq[0] + window_seconds - now) + 1)
                if ip_for_ban:
                    sq = self._strikes[ip_for_ban]
                    s_cutoff = now - 60
                    while sq and sq[0] <= s_cutoff:
                        sq.popleft()
                    sq.append(now)
                    if len(sq) >= 6:
                        self._banned_until[ip_for_ban] = now + 300
                        sq.clear()
                        retry_after = 300
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please slow down and try again shortly.",
                    headers={"Retry-After": str(retry_after)},
                )
            dq.append(now)

            if len(self._hits) > 8000:
                stale_keys = [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]
                for stale in stale_keys:
                    del self._hits[stale]

    @contextmanager
    def limit_concurrency(self, bucket: str, ip: str, max_concurrent: int):
        key = f"{bucket}:{ip}"
        with self._lock:
            current = self._inflight[key]
            if current >= max_concurrent:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many concurrent operations from your IP. Please wait for current requests to finish.",
                    headers={"Retry-After": "3"},
                )
            self._inflight[key] = current + 1
        try:
            yield
        finally:
            with self._lock:
                remaining = self._inflight.get(key, 1) - 1
                if remaining <= 0:
                    self._inflight.pop(key, None)
                else:
                    self._inflight[key] = remaining

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()
            self._strikes.clear()
            self._banned_until.clear()
            self._inflight.clear()


rate_limiter = SlidingWindowRateLimiter()


def get_client_ip(request: Request) -> str:
    # Prefer rightmost proxy-appended IP in X-Forwarded-For to prevent client header spoofing
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            return parts[-1]
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def enforce_rate_limit(request: Request, bucket: str, limit: int, window_seconds: int) -> None:
    ip = get_client_ip(request)
    rate_limiter.check(f"{bucket}:{ip}", limit=limit, window_seconds=window_seconds, ip_for_ban=ip)
