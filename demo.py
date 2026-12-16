"""Run the failure stories from the interview, one by one.

    python demo.py            # all scenarios
    python demo.py burst      # one scenario: services | burst | outage | timeout | bounce | dlq | crash
    python demo.py real --to you@example.com [--name Ann]   # send ONE real email (needs .env)

Time is simulated (SimClock), so 10 minutes of waiting takes milliseconds.
"""
import argparse
import os
import sys
import time

from emailsvc.clock import Clock
from emailsvc.config import load_env, make_sender
from emailsvc.queue import RabbitQueue
from emailsvc.system import System
from services.auth_service import AuthService
from services.billing_service import BillingService
from services.orders_service import OrdersService

BAR = "=" * 70


def title(t, note):
    print(f"\n{BAR}\n{t}\n  {note}\n{BAR}")


def services():
    title("0. MICROSERVICES use the email service through the broker",
          "Auth, Billing, Orders only publish a request (template + data). Email service does the rest.")
    s = System(log=print)
    auth = AuthService(s.client("auth-service"))
    billing = BillingService(s.client("billing-service"))
    orders = OrdersService(s.client("orders-service"))
    auth.register(1, "Ann", "ann@example.com")
    billing.issue_invoice("INV-1042", "Bob", "bob@example.com", "$250.00", "30 Dec")
    billing.issue_invoice("INV-1042", "Bob", "bob@example.com", "$250.00", "30 Dec")  # caller retry
    orders.mark_shipped("A-77", "Cy", "cy@example.com")
    orders.send_promo("dee@example.com")                                              # bad template
    s.run()
    print("per service:", s.store.counts_by_source())
    print("rejected requests:", [(j["source"], j["error"]) for j in s.queue.dead_jobs()])
    row = s.store.db.execute("SELECT subject FROM messages WHERE template='invoice'").fetchone()
    print("rendered subject:", row["subject"], "| invoice emails sent:",
          len([1 for _ in s.ses.delivered]) - 2)


def burst():
    title("1. BURST: 30 emails at once, SES limit 5/sec",
          "Before = no rate limiter (workers go as fast as they can). After = token bucket.")
    for label, rate, burst_size in (("BEFORE (no limiter)", 10_000, 10_000), ("AFTER  (token bucket 4.5/s)", 4.5, 1)):
        s = System(rate=rate, burst=burst_size, breaker_threshold=10_000)
        ids = [s.send(f"user{i}@example.com") for i in range(30)]
        s.run()
        done = s.store.counts()
        print(f"{label:<28} throttle errors={s.ses.throttle_errors:<4} "
              f"sent={done.get('sent', 0)}/30  took={s.clock.now() - s.t0:5.1f}s")


def outage():
    title("2. SES OUTAGE: 6 errors in a row",
          "Circuit breaker opens after 5 failures, workers pause, then probe and resume.")
    s = System(log=print)
    s.ses.script(*["unavailable"] * 6)
    for i in range(4):
        s.send(f"user{i}@example.com")
    s.run()
    print("result:", s.store.counts(), "| breaker:", s.breaker.state)


def timeout():
    title("3. TIMEOUT: did SES send it or not?  (Q1)",
          "A: SES accepted but reply lost.  B: request never arrived.  Both look the same: a timeout.")
    s = System(log=print)
    s.ses.script("timeout_after_accept", "timeout_lost")
    a = s.send("a@example.com", "Password reset A")
    b = s.send("b@example.com", "Password reset B")
    s.run()
    print("result:", s.store.counts())
    print(f"emails SES really delivered: {len(s.ses.delivered)} (A once, B once, NO duplicates)")
    assert s.ses.delivered.count(a) == 1 and s.ses.delivered.count(b) == 1


def bounce():
    title("4. BOUNCE: hard bounce -> suppression list",
          "SES -> SNS -> webhook adds the address. Next send is skipped.")
    s = System(log=print)
    s.send("old-user@bounce.test")
    s.run()
    s.send("old-user@bounce.test")
    s.run()
    print("result:", s.store.counts(), "| SES calls:", len(s.ses.delivered))


def dlq():
    title("5. RETRY LIMIT -> DEAD-LETTER QUEUE",
          "Throttled every time. Exponential backoff + jitter, 3 attempts, then DLQ for a human.")
    s = System(max_attempts=3, log=print)
    s.ses.script("throttle", "throttle", "throttle")
    s.send("stuck@example.com")
    s.run()
    print("result:", s.store.counts(), "| dead-letter queue:", s.queue.dead_jobs())


def crash():
    title("6. WORKER CRASH: reconciler safety net",
          "Worker dies mid-send, status stuck in 'sending'. Sweeper finds it and checks SES by our id.")
    s = System(log=print)
    mid = s.send("c@example.com")
    s.queue.pop()                      # worker took the job...
    s.store.start_attempt(mid)         # ...marked 'sending'...
    s.ses.send(mid, "c@example.com", "", "")  # ...SES got it... and the worker died here
    s.clock.sleep(s.reconciler.stale_after + 1)
    print("sweeper found:", s.reconciler.sweep(), "stuck message")
    s.run()
    print("result:", s.store.counts(), "| delivered once:", s.ses.delivered.count(mid) == 1)


def real(argv):
    p = argparse.ArgumentParser(prog="demo.py real")
    p.add_argument("--to", required=True)
    p.add_argument("--name", default="there")
    args = p.parse_args(argv)

    load_env(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    try:
        sender = make_sender()
    except ValueError as e:
        sys.exit(str(e))
    if sender is None:
        sys.exit("No real provider. Copy .env.example to .env and fill it in (see README).")

    url = os.environ.get("RABBITMQ_URL")          # unset -> in-memory broker
    s = System(clock=Clock(), queue=RabbitQueue(url) if url else None,
               ses=sender, check_delay=10, log=print)
    AuthService(s.client("auth-service")).register(int(time.time()), args.name, args.to)

    deadline = time.time() + 120
    row = None
    while time.time() < deadline:
        busy = s.worker.step()
        row = s.store.db.execute("SELECT status, last_error FROM messages").fetchone()
        if row and row["status"] in ("sent", "failed", "dead", "suppressed", "skipped_unknown"):
            break
        if not busy:
            if not row and not url:
                break                              # request was rejected
            time.sleep(0.2)

    if row is None:
        sys.exit("request rejected: " + "; ".join(j.get("error", "?") for j in s.queue.dead_jobs()))
    print(f"status: {row['status']}" + ("" if row["status"] == "sent" else f"  ({row['last_error']})"))
    if row["status"] != "sent":
        sys.exit(1)


SCENARIOS = dict(services=services, burst=burst, outage=outage, timeout=timeout, bounce=bounce, dlq=dlq, crash=crash)

if __name__ == "__main__":
    pick = sys.argv[1] if len(sys.argv) > 1 else "all"
    if pick == "real":
        sys.exit(real(sys.argv[2:]))
    for name, fn in SCENARIOS.items():
        if pick in ("all", name):
            fn()
