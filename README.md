# Email notification microservice (demo)

A small, readable rebuild of the email service I built at ARITS: a standalone
**microservice with its own RabbitMQ broker** that every other service in the
platform uses to send email. Other services never touch SES. They publish a
request (template name + data) and this service renders, rate-limits, retries,
reconciles and tracks bounces for them. Original code, no employer code.

Runs fully offline: AWS SES is replaced by `FakeSES` (same failure modes), and the
broker has an in-memory twin so tests and the demo need no RabbitMQ.

![architecture](architecture.png)

## Live demo commands

```bash
python3 demo.py services
```

```bash
python3 demo.py burst
```

```bash
python3 demo.py timeout
```

```bash
python3 -m pytest -q
```

Real email (needs `.env`, see "Send a real email"):

```bash
python3 demo.py real --to alauddinsaikat71@gmail.com --name Saikat
```

## How other services use it

```python
# in billing-service (services/billing_service.py)
email.send(to, "invoice", {"name": "Bob", "invoice_no": "INV-1042", "amount": "$250", "due_date": "30 Dec"},
           request_id="invoice-INV-1042")
```

`EmailClient` only publishes `{"type": "request", "source", "request_id", "to", "template", "data", "kind"}`
to RabbitMQ. That is the whole contract. Three example clients are in `services/`
(auth: welcome + password reset, billing: invoice, orders: shipped + a deliberately bad promo).

- **Templates** (`templates.py`): callers send a template name + variables, never raw HTML. One place for wording and layout. Missing variables or unknown template are rejected with a reason. Values are HTML-escaped.
- **Idempotent requests**: `request_id` is the caller's key. A caller that retries after its own timeout does not create a second email.
- **Rejected requests** go to the dead-letter queue with the error, so a typo in one service is visible, not silent.
- **Per-source tracking**: every email row records which service asked for it.

## Flow

1. A microservice publishes a request to RabbitMQ (`email.jobs`).
2. **Intake** validates, dedupes, renders the template, saves the row (`status=queued`) and enqueues the send job.
3. **Worker**: suppression list, circuit breaker, token bucket, SES.
4. Outcome: sent / retry with backoff + jitter (RabbitMQ TTL wait queue) / dead-letter queue / `unknown` on timeout (delayed check job, reconciler asks SES by our own message id).
5. Bounces and complaints arrive from SNS and go on the suppression list.

RabbitMQ holds three queues: `email.jobs` (ready), `email.wait` (per-message TTL, dead-letters back into `email.jobs`, used for retries and checks) and `email.dlq`.

## Run it

```bash
pip install -r requirements.txt
python demo.py              # all scenarios (simulated time, instant)
python demo.py timeout      # one of: services burst outage timeout bounce dlq crash
python demo.py services     # 3 microservices -> email service (templates, dedupe, rejects)
python -m pytest -q         # 26 tests (RabbitMQ test auto-skips if no broker)
docker compose up --build   # real RabbitMQ + API + worker
docker compose run --rm worker python -m services.run_examples   # publish from "other services"
curl localhost:8000/templates
curl localhost:8000/messages/<id>
```

Magic addresses in the fake: `@bounce.test` hard-bounces, `@complain.test`
complains, `@invalid.test` is rejected.

## Send a real email (Gmail)

1. Turn on 2-Step Verification, then create an app password at <https://myaccount.google.com/apppasswords>.
2. `cp .env.example .env`, then put your address and the app password in `.env` (gitignored).
3. `python demo.py real --to you@gmail.com --name You`

`gmail_sender.py` has the same methods as `FakeSES`, so the worker, rate limiter and retries do not change.
SMTP has no status lookup or bounce webhook, so after a timeout the reconciler uses its "cannot tell" rule.

## What each piece solves

| File | Problem | Idea |
|---|---|---|
| `ratelimiter.py` | Bursts hit the SES limit, 100+ throttling errors a day | Token bucket, set slightly under the quota |
| `retry.py`, `worker.py` | Immediate retries made bursts worse | Exponential backoff + jitter, retry limit |
| `queue.py` | Failed emails vanished or looped | RabbitMQ queues + dead-letter queue for a human |
| `templates.py`, `intake.py`, `client.py` | Every service building its own emails | Shared templates, one contract, idempotent requests |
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
- The worker acks a job when it receives it. A crash can lose that job from RabbitMQ and the sweeper repairs it from the DB. Real fix: manual ack after processing, plus publisher confirms.
- Retry delay uses a per-message TTL queue, where a long delay can block shorter ones behind it. Production: the `rabbitmq-delayed-message-exchange` plugin or one wait queue per delay.
- Real service would also add: template versions, attachments, per-service rate quotas, auth between services, and a template preview endpoint.
- Add metrics + alarms: throttle errors, queue length, bounce rate, DLQ size.
- Real SES: replace `FakeSES` with a boto3 wrapper (`send`, `lookup` via event publishing to SNS/Firehose).
