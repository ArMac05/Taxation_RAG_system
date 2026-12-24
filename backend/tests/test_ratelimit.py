"""
Tests for RateLimiter
"""

import ratelimit
from ratelimit import RateLimiter

# 2 messages per 60 seconds: small, so the tests don't need many messages
LIMITS = ((2, 60),)


def test_under_the_limit_is_allowed():
    limiter = RateLimiter(LIMITS)
    assert limiter.check("alice") is None
    assert limiter.check("alice") is None


def test_over_the_limit_has_to_wait():
    limiter = RateLimiter(LIMITS)
    limiter.check("alice")
    limiter.check("alice")
    wait = limiter.check("alice")
    assert wait is not None
    assert 0 < wait <= 61


def test_visitors_do_not_affect_each_other():
    limiter = RateLimiter(LIMITS)
    limiter.check("alice")
    limiter.check("alice")
    assert limiter.check("alice") is not None
    assert limiter.check("bob") is None


def test_allowed_again_after_waiting(monkeypatch):
    # A pretend clock, so the test doesn't really wait a minute
    now = 1000.0
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: now)
    limiter = RateLimiter(LIMITS)
    limiter.check("alice")
    limiter.check("alice")
    now = 1030.0
    assert limiter.check("alice") is not None  # still blocked, and this try isn't counted
    now = 1061.0
    assert limiter.check("alice") is None
    assert limiter.check("alice") is None      # both places are free again
