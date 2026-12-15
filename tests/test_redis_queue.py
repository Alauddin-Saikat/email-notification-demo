"""Runs only if a Redis server is reachable on localhost:6379."""
import pytest
import redis

from emailsvc.queue import RedisQueue
from emailsvc.system import System

try:
    r = redis.Redis(decode_responses=True)
    r.ping()
except Exception:
    pytest.skip("no redis", allow_module_level=True)


def test_redis_queue_end_to_end():
    r.flushdb()
    s = System(queue=RedisQueue(r, "test"))
    s.ses.script("timeout_after_accept")
    ids = [s.send(f"u{i}@example.com") for i in range(5)]
    s.run()
    assert s.store.counts() == {"sent": 5}
    assert sorted(s.ses.delivered) == sorted(ids)
    assert s.queue.dead_jobs() == []
