import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    """
    Sliding-window limits per client. State lives in this process, so it resets on
    restart and isn't shared between several server processes; that's enough for one
    container. Behind a proxy or load balancer every request can appear to come from
    the proxy's IP: run uvicorn with --proxy-headers (and --forwarded-allow-ips) so
    request.client.host is the visitor's address.
    """

    def __init__(self, limits:tuple[tuple[int, int], ...]) -> None:
        self.limits = limits
        self.longest:int = max(window for _, window in limits)
        self.hits:dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, client:str) -> int | None:
        """Record a request; return seconds to wait if over a limit, else None."""
        now:float = time.monotonic()
        with self.lock:
            hits = self.hits[client]
            while hits and now - hits[0] > self.longest:
                hits.popleft()
            for limit, window in self.limits:
                recent = [t for t in hits if now - t < window]
                if len(recent) >= limit:
                    return int(window - (now - recent[0])) + 1
            hits.append(now)
            return None

