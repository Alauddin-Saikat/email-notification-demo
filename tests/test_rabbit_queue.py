"""Runs only if RabbitMQ is reachable on localhost:5672."""
import pytest

from emailsvc.clock import Clock
from emailsvc.queue import RabbitQueue
from emailsvc.system import System
from services.billing_service import BillingService

try:
    q = RabbitQueue(prefix="test")
except Exception:
    pytest.skip("no rabbitmq", allow_module_level=True)


def test_rabbit_end_to_end_with_real_delay():
    for name in (q.q_main, q.q_wait, q.q_dead):
        q.ch.queue_purge(name)
    s = System(clock=Clock(), queue=q, check_delay=1)   # real clock, 1s check delay
    s.ses.script("timeout_after_accept")
    BillingService(s.client("billing")).issue_invoice("INV-1", "Bob", "bob@example.com", "$5", "1 Jan")
    import time
    deadline = time.time() + 10
    while time.time() < deadline and s.store.counts().get("sent") != 1:
        s.worker.step(); time.sleep(0.1)
    assert s.store.counts() == {"sent": 1}
    assert len(s.ses.delivered) == 1          # delayed check ran via TTL queue, no duplicate
    assert q.dead_jobs() == []
