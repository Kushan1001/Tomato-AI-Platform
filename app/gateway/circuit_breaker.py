import time


class CircuitBreaker:
    """Stops calls to a provider that keeps failing.

    CLOSED     normal, every request is allowed
    OPEN       after `failure_threshold` failures in a row, nothing is sent
    HALF_OPEN  after `recovery_time` seconds, one trial request is sent:
               success closes the circuit, failure opens it again
    """

    def __init__(self, failure_threshold=5, recovery_time=30):
        self.failure_threshold = failure_threshold
        self.recovery_time = recovery_time
        self.failure_count = 0
        self.state = "CLOSED"
        self.opened_at = None

    def allow_request(self):
        if self.state == "CLOSED":
            return True

        # In HALF_OPEN the clock restarts too, so a trial request that never
        # reports back cannot block the provider for good.
        if time.monotonic() - self.opened_at >= self.recovery_time:
            self.state = "HALF_OPEN"
            self.opened_at = time.monotonic()
            return True

        return False

    def record_success(self):
        self.failure_count = 0
        self.state = "CLOSED"
        self.opened_at = None

    def record_failure(self):
        self.failure_count += 1

        if self.state == "HALF_OPEN" or self.failure_count >= self.failure_threshold:
            self.state = "OPEN"
            self.opened_at = time.monotonic()
