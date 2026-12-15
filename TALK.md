# 20-minute walkthrough (Acturia, Wed 16 Dec)

Say once at the start: "this is a rebuild I wrote of the email service I built at ARITS, not company code."

**Before the call:** open `architecture.png` (or README) in a browser tab, repo in VS Code,
terminal in the repo folder. Close other windows, zoom text up. Run `python -m pytest -q` once, it should be green.

## The story in one breath
At ARITS the platform had many microservices. I built the email service as its own microservice
with its own RabbitMQ. Other services (auth, billing, orders) never touched SES: they published a
request with a template name and data. My service rendered the template, sent it at a safe rate,
retried safely, reconciled timeouts and handled bounces. 10k+ emails a day.

## Minute-by-minute

| Min | Part | What to do / say |
|---|---|---|
| 0-2 | **Problem** | Many services need email. If each builds its own: duplicated SES code, inconsistent templates, no shared rate limit, bounce chaos. So one email microservice with one contract. Hard parts: SES limits, provider failures and timeouts, sender reputation. |
| 2-6 | **Architecture** | Show the PNG, left to right. Services publish to RabbitMQ. Intake validates, dedupes by `request_id`, renders the template, saves the row. Worker: suppression list, circuit breaker, token bucket, SES. Outcomes: sent, retry (RabbitMQ TTL wait queue), DLQ, unknown + reconciler, SNS bounce to suppression list. |
| 6-12 | **Code walk** | In this order, about 1 min each: `services/billing_service.py` (how a client uses it, 3 lines) -> `intake.py` -> `templates.py` -> `worker.py` `send()` -> `ratelimiter.py` -> `reconciler.py`. Point at the idea, do not read every line. |
| 12-18 | **Live demo** | `python demo.py services` (3 services, template rendered, caller retry deduped, bad template rejected with a reason). Then `python demo.py burst` (54 throttle errors to 0). Then `python demo.py timeout` (SES accepted but reply lost: marked unknown, checked by our id, no duplicate). Real story: throttling errors from 100+ a day to near zero, bounce rate fell below the SES review threshold, alarms on throttling, queue length, bounce rate. |
| 18-20 | **What I would improve** | Manual ack + publisher confirms, delayed-message exchange plugin, shared rate limiter across workers, SKIP LOCKED in Postgres, template versioning + preview, per-service quotas, metrics. Then ask them a question. |

## Demo commands (copy-paste)

```
python demo.py services
python demo.py burst
python demo.py timeout
python demo.py outage      # if asked about circuit breaker
python demo.py bounce      # if asked about reputation
python -m pytest -q        # if asked about testing
```

## Likely follow-up questions

- **Why a separate email microservice?** One owner for SES limits, templates, bounces and retries. Other teams get a simple contract and cannot get email wrong. It can scale and fail independently.
- **Why RabbitMQ?** Durable queues, acks, dead-letter exchanges, per-message TTL for delays, decouples services from the email service being slow or down (requests wait in the queue).
- **What does a service send?** Template name + data + optional `request_id`. Never HTML, never SES details.
- **What if a service retries its request?** `request_id` is a dedupe key (`source:request_id`), so no second email.
- **What if the template or data is wrong?** Rejected at intake, dead-lettered with the error, visible instead of silent.
- **Why not exactly-once?** Network can lose the reply, so sender cannot know. At-least-once + dedup (our message id as idempotency key) gives the same result safely.
- **Why jitter?** Without it every failed job retries at the same moment and recreates the burst.
- **Two workers sending the same email?** Status check + claim row (SKIP LOCKED in Postgres), plus SES idempotency key / fixed Message-ID.
- **Breaker vs retry?** Retry handles one bad email. Breaker handles the provider being down.
- **How do you know it works?** Scripted-fault tests (`tests/`), and in prod: throttling errors, queue length, bounce rate, DLQ size alarms.
- **Is ARITS code in here?** No. Written from scratch for this interview, same ideas.

## If something breaks live
Say "simulated time, so it is instant" and move on. Fallback: `architecture.png`, and `animations/q1_timeout_flow.html` from the project files.
