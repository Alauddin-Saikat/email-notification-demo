"""Token bucket: tokens refill at `rate` per second, up to `capacity`.
Each send costs one token. No token -> wait. Smooths bursts to the SES limit."""


class TokenBucket:
    def __init__(self, rate, capacity, clock):
        self.rate, self.capacity, self.clock = rate, capacity, clock
        self.tokens = float(capacity)
        self.last = clock.now()

    def _refill(self):
        now = self.clock.now()
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
        self.last = now

    def acquire(self):
        """Block until a token is available. Returns seconds waited."""
        waited = 0.0
        while True:
            self._refill()
            if self.tokens >= 1:
                self.tokens -= 1
                return waited
            wait = (1 - self.tokens) / self.rate
            self.clock.sleep(wait)
            waited += wait
