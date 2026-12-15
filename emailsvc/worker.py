"""The sending worker. One job = one email attempt.

send path:  suppression? -> breaker open? -> rate limit -> call SES -> record result
"""
import random

from .retry import backoff_delay
from .ses_fake import (MessageRejected, SESTimeout, ServiceUnavailable,
                       ThrottlingError)


class Worker:
    def __init__(self, queue, store, ses, limiter, breaker, reconciler, clock,
                 intake=None, max_attempts=5, check_delay=300, rng=None,
                 log=lambda *a, **k: None):
        self.queue, self.store, self.ses = queue, store, ses
        self.limiter, self.breaker, self.reconciler = limiter, breaker, reconciler
        self.clock, self.max_attempts, self.check_delay = clock, max_attempts, check_delay
        self.rng = rng or random.Random(0)
        self.intake = intake
        self.log = log

    # -- loop ---------------------------------------------------------------
    def step(self):
        """Do one unit of work. Returns False if nothing to do right now."""
        for job in self.queue.pop_due(self.clock.now()):   # delayed -> ready
            self.queue.push(job)
        job = self.queue.pop()
        if job is None:
            return False
        if job["type"] == "request":
            self.intake.handle(job)         # a request from another microservice
        elif job["type"] == "check":
            self.reconciler.check(job["id"])
        else:
            self.send(job["id"])
        return True

    # -- send ---------------------------------------------------------------
    def send(self, mid):
        m = self.store.get(mid)
        if m is None or m["status"] not in ("queued", "sending"):
            return                                     # already handled
        if self.store.is_suppressed(m["to_addr"]):
            self.store.set_status(mid, "suppressed")
            self.log("skip", id=mid[:6], to=m["to_addr"], why="on suppression list")
            return
        if not self.breaker.allow():                   # SES is struggling: wait
            wait = self.breaker.retry_after()
            self.queue.push_delayed({"type": "send", "id": mid}, self.clock.now() + wait)
            self.log("breaker_open", id=mid[:6], retry_in=f"{wait:.0f}s")
            return

        waited = self.limiter.acquire()                # steady pace, no bursts
        self.store.start_attempt(mid)
        attempt = m["attempts"] + 1
        try:
            self.ses.send(mid, m["to_addr"], m["subject"], m["body"], m["html"])
        except (ThrottlingError, ServiceUnavailable) as e:
            self.breaker.record_failure()
            self.log("ses_error", id=mid[:6], err=type(e).__name__, breaker=self.breaker.state)
            self._retry_later(mid, attempt, str(e))
        except SESTimeout:
            # Do NOT retry blindly: SES may have sent it. Mark unknown, check later.
            self.store.set_status(mid, "unknown", "timeout")
            self.queue.push_delayed({"type": "check", "id": mid},
                                    self.clock.now() + self.check_delay)
            self.log("timeout", id=mid[:6], status="unknown", check_in=f"{self.check_delay}s")
        except MessageRejected as e:
            self.store.set_status(mid, "failed", str(e))
            self.log("rejected", id=mid[:6], err=str(e))
        else:
            self.breaker.record_success()
            self.store.set_status(mid, "sent")
            self.log("sent", id=mid[:6], to=m["to_addr"], attempt=attempt,
                     waited=f"{waited:.2f}s")

    def _retry_later(self, mid, attempt, err):
        if attempt >= self.max_attempts:
            self.store.set_status(mid, "dead", err)
            self.queue.push_dead({"type": "send", "id": mid})
            self.log("dead_letter", id=mid[:6], attempts=attempt)
            return
        delay = backoff_delay(attempt, rng=self.rng)
        self.store.set_status(mid, "queued", err)
        self.queue.push_delayed({"type": "send", "id": mid}, self.clock.now() + delay)
        self.log("retry", id=mid[:6], attempt=attempt, in_=f"{delay:.1f}s")
