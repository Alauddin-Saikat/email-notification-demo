"""Circuit breaker. closed = normal, open = stop calling SES, half_open = one probe."""


class CircuitBreaker:
    def __init__(self, clock, threshold=5, cooldown=30.0):
        self.clock, self.threshold, self.cooldown = clock, threshold, cooldown
        self.state = "closed"
        self.failures = 0
        self.opened_at = 0.0

    def allow(self):
        if self.state == "open":
            if self.clock.now() - self.opened_at >= self.cooldown:
                self.state = "half_open"  # let one probe through
                return True
            return False
        return True

    def retry_after(self):
        return max(0.0, self.opened_at + self.cooldown - self.clock.now())

    def record_success(self):
        self.state, self.failures = "closed", 0

    def record_failure(self):
        self.failures += 1
        if self.state == "half_open" or self.failures >= self.threshold:
            self.state = "open"
            self.opened_at = self.clock.now()
