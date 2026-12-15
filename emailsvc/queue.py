"""Broker. Same interface, two backends: in-memory (tests/demo) and RabbitMQ.

Three structures:
  main queue     jobs ready to run now         (RabbitMQ queue  email.jobs)
  delayed jobs   retries and status checks     (RabbitMQ wait queue with TTL,
                 that must run later            dead-letters back into email.jobs)
  dead letters   jobs that ran out of retries  (RabbitMQ queue  email.dlq)
"""
import json
import time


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


class RabbitQueue:
    """RabbitMQ backend (pika). Delay trick: publish to `email.wait` with a
    per-message TTL; when it expires RabbitMQ dead-letters it into `email.jobs`.
    (Production alternative: the rabbitmq-delayed-message-exchange plugin.
    Caveat of per-message TTL: a long delay at the head of the wait queue
    blocks shorter ones behind it. Fine for this demo.)"""

    def __init__(self, url="amqp://guest:guest@localhost:5672/%2F", prefix="email"):
        import pika
        self.pika = pika
        self.conn = pika.BlockingConnection(pika.URLParameters(url))
        self.ch = self.conn.channel()
        self.q_main, self.q_wait, self.q_dead = f"{prefix}.jobs", f"{prefix}.wait", f"{prefix}.dlq"
        self.ch.queue_declare(self.q_main, durable=True)
        self.ch.queue_declare(self.q_dead, durable=True)
        self.ch.queue_declare(self.q_wait, durable=True, arguments={
            "x-dead-letter-exchange": "",              # default exchange
            "x-dead-letter-routing-key": self.q_main,  # expired -> back to jobs
        })

    def _publish(self, queue, job, **props):
        self.ch.basic_publish(
            "", queue, json.dumps(job).encode(),
            properties=self.pika.BasicProperties(delivery_mode=2, **props))  # persistent

    def push(self, job):
        self._publish(self.q_main, job)

    def pop(self):
        # NOTE: acked on receive (simple). A real worker acks after processing;
        # the sweeper repairs anything lost in a crash (see README).
        method, _, body = self.ch.basic_get(self.q_main, auto_ack=True)
        return json.loads(body) if method else None

    def push_delayed(self, job, due):
        ttl_ms = max(0, int((due - time.time()) * 1000))
        self._publish(self.q_wait, job, expiration=str(ttl_ms))

    def pop_due(self, now):
        return []          # RabbitMQ moves expired jobs itself

    def next_due(self):
        return None

    def push_dead(self, job):
        self._publish(self.q_dead, job)

    def dead_jobs(self):
        out, last = [], None
        while True:
            method, _, body = self.ch.basic_get(self.q_dead, auto_ack=False)
            if not method:
                break
            out.append(json.loads(body))
            last = method.delivery_tag
        if last is not None:
            self.ch.basic_nack(last, multiple=True, requeue=True)  # leave them in the DLQ
        return out
