import json
import random

from emailsvc.bounce import handle_sns
from emailsvc.breaker import CircuitBreaker
from emailsvc.clock import SimClock
from emailsvc.ratelimiter import TokenBucket
from emailsvc.retry import backoff_delay
from emailsvc.system import System


def test_rate_limiter_never_exceeds_limit():
    s = System()
    for i in range(40):
        s.send(f"u{i}@example.com")
    s.run()
    assert s.ses.throttle_errors == 0
    assert s.store.counts() == {"sent": 40}


def test_without_limiter_ses_throttles_but_retries_still_deliver():
    s = System(rate=10_000, burst=10_000, breaker_threshold=10_000)
    for i in range(20):
        s.send(f"u{i}@example.com")
    s.run()
    assert s.ses.throttle_errors > 0
    assert s.store.counts() == {"sent": 20}


def test_token_bucket_spacing():
    c = SimClock()
    tb = TokenBucket(rate=2, capacity=1, clock=c)
    t0 = c.now()
    for _ in range(5):
        tb.acquire()
    assert c.now() - t0 == 2.0  # first free, then 4 waits of 0.5s


def test_backoff_grows_is_jittered_and_capped():
    rng = random.Random(1)
    d = [backoff_delay(n, base=2, cap=60, rng=rng) for n in range(1, 8)]
    assert 1 <= d[0] <= 2 and 2 <= d[1] <= 4
    assert all(x <= 60 for x in d)
    assert backoff_delay(3, rng=random.Random(1)) != backoff_delay(3, rng=random.Random(2))


def test_retry_limit_sends_to_dead_letter_queue():
    s = System(max_attempts=3)
    s.ses.script("throttle", "unavailable", "throttle")
    mid = s.send("a@example.com")
    s.run()
    assert s.store.get(mid)["status"] == "dead"
    assert s.queue.dead_jobs() == [{"type": "send", "id": mid}]


def test_circuit_breaker_opens_then_recovers():
    c = SimClock()
    b = CircuitBreaker(c, threshold=3, cooldown=30)
    for _ in range(3):
        b.record_failure()
    assert b.state == "open" and not b.allow()
    c.sleep(30)
    assert b.allow() and b.state == "half_open"
    b.record_success()
    assert b.state == "closed"


def test_outage_pauses_workers_and_everything_eventually_sends():
    s = System()
    s.ses.script(*["unavailable"] * 6)
    for i in range(4):
        s.send(f"u{i}@example.com")
    s.run()
    assert s.store.counts() == {"sent": 4}
    assert len(s.ses.delivered) == 4


def test_timeout_after_accept_is_not_resent():
    s = System()
    s.ses.script("timeout_after_accept")
    mid = s.send("a@example.com")
    s.run()
    assert s.store.get(mid)["status"] == "sent"
    assert s.ses.delivered == [mid]  # exactly one real email


def test_timeout_lost_is_resent_after_check():
    s = System()
    s.ses.script("timeout_lost")
    mid = s.send("a@example.com")
    s.run()
    assert s.store.get(mid)["status"] == "sent"
    assert s.store.get(mid)["attempts"] == 2
    assert s.ses.delivered == [mid]


def test_unknown_and_lookup_down_policy_by_business_risk():
    s = System()
    s.ses.lookup_down = True
    s.ses.script("timeout_lost", "timeout_lost")
    otp = s.send("a@example.com", kind="transactional")
    promo = s.send("b@example.com", kind="marketing")
    s.run()
    assert s.store.get(otp)["status"] == "sent"             # resend: duplicate > missing
    assert s.store.get(promo)["status"] == "skipped_unknown"  # skip: not worth a duplicate


def test_webhook_settles_status_so_check_does_nothing():
    s = System()
    s.ses.script("timeout_after_accept")
    mid = s.send("a@example.com")
    s.worker.step()
    assert s.store.get(mid)["status"] == "unknown"
    s.store.set_status(mid, "sent")  # delivery webhook arrived first
    s.run()
    assert s.store.get(mid)["status"] == "sent" and len(s.ses.delivered) == 1


def test_hard_bounce_and_complaint_suppress_but_soft_bounce_does_not():
    s = System()
    for addr, kind in (("a@x.com", "Bounce"), ("b@x.com", "Complaint")):
        msg = {"notificationType": kind,
               "bounce": {"bounceType": "Permanent", "bouncedRecipients": [{"emailAddress": addr}]},
               "complaint": {"complainedRecipients": [{"emailAddress": addr}]}}
        handle_sns({"Type": "Notification", "Message": json.dumps(msg)}, s.store)
    soft = {"notificationType": "Bounce", "bounce": {"bounceType": "Transient",
            "bouncedRecipients": [{"emailAddress": "c@x.com"}]}}
    handle_sns({"Type": "Notification", "Message": json.dumps(soft)}, s.store)
    assert s.store.is_suppressed("A@x.com") and s.store.is_suppressed("b@x.com")
    assert not s.store.is_suppressed("c@x.com")


def test_suppressed_address_is_never_sent_to():
    s = System()
    s.send("gone@bounce.test")
    s.run()
    again = s.send("gone@bounce.test")
    s.run()
    assert s.store.get(again)["status"] == "suppressed"
    assert len(s.ses.delivered) == 1


def test_permanent_rejection_fails_without_retry():
    s = System()
    mid = s.send("nobody@invalid.test")
    s.run()
    m = s.store.get(mid)
    assert m["status"] == "failed" and m["attempts"] == 1


def test_sweeper_recovers_message_stuck_in_sending():
    s = System()
    mid = s.send("a@example.com")
    s.queue.pop()
    s.store.start_attempt(mid)          # worker crashed here
    assert s.reconciler.sweep() == 0    # too fresh
    s.clock.sleep(s.reconciler.stale_after + 1)
    assert s.reconciler.sweep() == 1
    s.run()
    assert s.store.get(mid)["status"] == "queued" or s.store.get(mid)["status"] == "sent"
    s.run()
    assert s.store.get(mid)["status"] == "sent" and s.ses.delivered == [mid]
