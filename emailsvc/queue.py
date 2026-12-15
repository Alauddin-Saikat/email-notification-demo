"""Job queues. Same interface, two backends: in-memory (tests/demo) and Redis.

Three structures:
  main queue     jobs ready to run now        (Redis LIST)
  delayed set    jobs to run at a later time  (Redis ZSET, score = due time)
  dead letters   jobs that ran out of retries (Redis LIST)
"""
import json
import uuid


class MemoryQueue:
    def __init__(self):
        self.main = []
        self.delayed = []  # list of (due, job)
        self.dead = []

    def push(self, job):
        self.main.append(job)

    def pop(self):
        return self.main.pop(0) if self.main else None

    def push_delayed(self, job, due):
        self.delayed.append((due, job))

    def pop_due(self, now):
        due = [j for d, j in sorted(self.delayed, key=lambda x: x[0]) if d <= now]
        self.delayed = [(d, j) for d, j in self.delayed if d > now]
        return due

    def next_due(self):
        return min((d for d, _ in self.delayed), default=None)

    def push_dead(self, job):
        self.dead.append(job)

    def dead_jobs(self):
        return list(self.dead)


class RedisQueue:
    def __init__(self, client, prefix="email"):
        self.r = client
        self.k_main = f"{prefix}:queue"
        self.k_delayed = f"{prefix}:delayed"
        self.k_dead = f"{prefix}:dlq"

    def push(self, job):
        self.r.rpush(self.k_main, json.dumps(job))

    def pop(self):
        raw = self.r.lpop(self.k_main)
        return json.loads(raw) if raw else None

    def push_delayed(self, job, due):
        # nonce keeps two identical jobs from collapsing into one ZSET member
        self.r.zadd(self.k_delayed, {json.dumps({**job, "_n": uuid.uuid4().hex}): due})

    def pop_due(self, now):
        out = []
        for raw in self.r.zrangebyscore(self.k_delayed, "-inf", now):
            if self.r.zrem(self.k_delayed, raw):  # only one worker wins the claim
                job = json.loads(raw)
                job.pop("_n", None)
                out.append(job)
        return out

    def next_due(self):
        first = self.r.zrange(self.k_delayed, 0, 0, withscores=True)
        return first[0][1] if first else None

    def push_dead(self, job):
        self.r.rpush(self.k_dead, json.dumps(job))

    def dead_jobs(self):
        return [json.loads(x) for x in self.r.lrange(self.k_dead, 0, -1)]
