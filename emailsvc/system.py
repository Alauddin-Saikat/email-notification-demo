"""Wires the email microservice together. Used by the demo, the tests and Docker."""
import random

from .bounce import handle_sns
from .breaker import CircuitBreaker
from .client import EmailClient
from .clock import SimClock
from .intake import Intake
from .queue import MemoryQueue
from .ratelimiter import TokenBucket
from .reconciler import Reconciler
from .ses_fake import FakeSES
from .store import Store
from .worker import Worker


class System:
    def __init__(self, clock=None, queue=None, store=None, ses=None, rate=4.5,
                 burst=1, max_attempts=5, check_delay=300, breaker_threshold=5,
                 breaker_cooldown=30.0, log=None, seed=0):
        self.clock = clock or SimClock()
        self.t0 = self.clock.now()
        self._log = log
        self.queue = queue or MemoryQueue()
        self.store = store or Store(self.clock)
        self.ses = ses or FakeSES(self.clock, max_per_sec=5)
        self.limiter = TokenBucket(rate, burst, self.clock)
        self.breaker = CircuitBreaker(self.clock, breaker_threshold, breaker_cooldown)
        self.reconciler = Reconciler(self.store, self.ses, self.queue, self.clock,
                                     max_attempts, log=self.log)
        self.intake = Intake(self.store, self.queue, self.log)
        self.worker = Worker(self.queue, self.store, self.ses, self.limiter,
                             self.breaker, self.reconciler, self.clock,
                             self.intake, max_attempts, check_delay, random.Random(seed), self.log)

    def log(self, event, **kw):
        if self._log:
            t = self.clock.now() - self.t0
            self._log(f"[t+{t:7.1f}s] {event:<13} " + " ".join(f"{k}={v}" for k, v in kw.items()))

    def send(self, to, subject="Hello", body="...", kind="transactional"):
        """What the API does: store first (status queued), then enqueue."""
        mid, _ = self.store.create(to, subject, body, kind)
        self.queue.push({"type": "send", "id": mid})
        return mid

    def client(self, source):
        """Client library for an example microservice (publishes to the broker)."""
        return EmailClient(self.queue, source)

    def deliver_sns(self):
        """Pretend SNS posted SES notifications to our webhook."""
        for env in self.ses.drain_events():
            for addr in handle_sns(env, self.store):
                self.log("suppressed", addr=addr)

    def run(self, max_steps=100_000):
        """Process until the queue is empty (jumps simulated time over waits)."""
        for _ in range(max_steps):
            if self.worker.step():
                self.deliver_sns()
                continue
            nxt = self.queue.next_due()
            if nxt is None:
                return
            self.clock.sleep(nxt - self.clock.now())
        raise RuntimeError("did not settle")
