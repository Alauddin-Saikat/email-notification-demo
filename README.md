# Email notification system (demo)

A small, readable rebuild of the kind of email service I worked on: a queue-backed
sender that stays inside the provider's rate limit, survives failures, and never
double-sends or silently loses an email. Original code, no employer code.

Runs fully offline: AWS SES is replaced by `FakeSES` (same failure modes).

## Architecture

![architecture](architecture.png)

Same diagram as Mermaid (renders on GitHub):

```mermaid
flowchart LR
    C[Client] -->|POST /send| API
    API -->|1. save status=queued| DB[(Message store<br/>+ suppression list)]
    API -->|2. push job| Q[(Redis queue)]
    Q --> W[Workers]
    W --> SUP{On suppression<br/>list?}
    SUP -->|no| BR{Circuit<br/>breaker}
    BR -->|closed| RL[Token bucket<br/>rate limiter]
    RL --> SES[(SES)]
    SES -->|ok| DB
    SES -->|throttle / 5xx| RT[Retry: backoff + jitter]
    RT -->|delayed set| Q
    RT -->|limit hit| DLQ[(Dead-letter queue)]
    SES -->|timeout| UNK[status = unknown<br/>delayed 'check' job]
    UNK --> REC[Reconciler:<br/>ask SES by OUR message id]
    SWEEP[Sweeper, every minute] --> REC
    REC -->|SES has it| DB
    REC -->|not found| Q
    SES -.->|bounce / complaint| SNS[SNS] -.->|POST /sns| DB
```

Redis holds three things: the ready queue (LIST), a delayed set for retries and
checks (ZSET, score = time due) and the dead-letter list.

## Run it

```bash
pip install -r requirements.txt
python demo.py              # all six failure stories (simulated time, instant)
python demo.py timeout      # one of: burst outage timeout bounce dlq crash
python -m pytest -q         # 16 tests (Redis test auto-skips if no Redis)
docker compose up --build   # real Redis + API + worker
curl -XPOST localhost:8000/send -d '{"to":"a@example.com","subject":"Hi"}'
curl localhost:8000/messages/<id>
```

Magic addresses in the fake: `@bounce.test` hard-bounces, `@complain.test`
complains, `@invalid.test` is rejected.

## What each piece solves

| File | Problem | Idea |
|---|---|---|
| `ratelimiter.py` | Bursts hit the SES limit, 100+ throttling errors a day | Token bucket, set slightly under the quota |
| `retry.py`, `worker.py` | Immediate retries made bursts worse | Exponential backoff + jitter, retry limit |
| `queue.py` | Failed emails vanished or looped | Dead-letter queue for a human |
| `breaker.py` | Hammering SES while it was down | Open after N failures, probe, resume |
| `bounce.py`, `store.py` | Bounce rate near the SES pause threshold | SNS webhook -> suppression list |
| `reconciler.py` | Timeout: was it sent? | Status `unknown`, look up by our own id, then decide |
| `ses_fake.py` | Testing without AWS | Fake with scripted faults and an idempotency key |

## Key design choices

- **Store first, then enqueue.** The message row exists before the job does, with our own id.
- **Timeout = unknown, not failed.** Never retry blindly. Check by our id, then resend only if SES never got it.
- **At-least-once, made safe.** Exactly-once is not possible over a network. Our id doubles as SES idempotency key / Message-ID, so a retry cannot make a second email.
- **If we cannot tell**: transactional (OTP, reset) resend, marketing skip.
- **Sweeper** catches anything the delayed check missed (worker crash).

## Known limits / what I would improve

- SQLite stands in for Postgres. Production: `SELECT ... FOR UPDATE SKIP LOCKED` to claim rows.
- Rate limiter and breaker are per worker process. With N workers, use a shared limiter in Redis (Lua script) or give each worker limit/N.
- Redis job claim is pop-then-process: a crash loses the job from Redis. The sweeper repairs it from the DB. A reliable-queue pattern (BRPOPLPUSH / streams) would be cleaner.
- Add metrics + alarms: throttle errors, queue length, bounce rate, DLQ size.
- Real SES: replace `FakeSES` with a boto3 wrapper (`send`, `lookup` via event publishing to SNS/Firehose).
