# 20-minute walkthrough (Acturia, Wed 16 Dec)

Say "this is a rebuild I wrote of the pattern I worked on at ARITS, not company code."

**Before the call:** open README (rendered diagram) in browser tab, repo in VS Code,
terminal in the repo folder with `python demo.py` ready. Close other windows. Zoom text up.
Run `python -m pytest -q` once so you know it is green.

## Minute-by-minute

| Min | Part | What to do / say |
|---|---|---|
| 0-2 | **Problem** | App sends 10k+ emails a day through SES. Three ways it hurts: SES limits sending rate, providers fail or time out, bad addresses hurt your sender reputation. Goal: fast, no lost emails, no duplicates, no bounce spiral. |
| 2-7 | **Architecture** | Show README diagram. Walk left to right: API saves row (status queued) and pushes to Redis; workers do suppression check, breaker, rate limit, SES; failures go to delayed set for retry, DLQ at the limit; timeouts become `unknown` and the reconciler checks; SNS feeds the suppression list. One line on why Redis (fast, simple delayed set) and why DB row first (source of truth). |
| 7-13 | **Code walk** | Open in this order, ~1 min each: `worker.py` `send()` (the whole flow in 40 lines) -> `ratelimiter.py` (10 lines) -> `retry.py` -> `breaker.py` -> `reconciler.py`. Do not read every line, point at the idea. |
| 13-18 | **Failure + fix (live)** | Terminal: `python demo.py burst` (54 throttle errors -> 0). Then `python demo.py timeout` (SES accepted but reply lost: marked unknown, checked by our id, no duplicate). Optional if time: `bounce`. Tell the real story: throttling errors >100/day to near zero, bounce rate below SES review threshold, alarms on throttling, queue length, bounce rate. |
| 18-20 | **What I would improve** | Shared rate limiter across workers (Redis Lua), SKIP LOCKED claiming in Postgres, reliable queue instead of pop-then-process, metrics and alerts, real SES adapter. Then stop and ask them a question. |

## Demo order (copy-paste)

```
python demo.py burst
python demo.py timeout
python demo.py outage      # if asked about circuit breaker
python demo.py bounce      # if asked about reputation
python -m pytest -q        # if asked about testing
```

## Likely follow-up questions

- **Why not exactly-once?** Network can lose the reply, so sender cannot know. At-least-once + dedup (idempotency key, our message id) gives the same result safely.
- **Why jitter?** Without it every failed job retries at the same moment and re-creates the burst.
- **What if two workers send the same email?** Status check + claim row (SKIP LOCKED), plus SES idempotency key / fixed Message-ID.
- **Breaker vs retry?** Retry handles one bad email. Breaker handles the provider being down, protects it and your queue.
- **How do you know it works?** Test with scripted faults (`tests/`), and in prod: throttling errors, queue length, bounce rate, DLQ size alarms.
- **Is ARITS code in here?** No. Written from scratch for this interview, same ideas.

## If something breaks live
Say "simulated time, so it is instant" and move on. Fallback: `animations/q1_timeout_flow.html` from the project files.
