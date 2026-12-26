import time

class CircuitBreaker:

    def __init__(self, failure_threshold = 3, recovery_time = 30):
        self.failure_threshold = failure_threshold
        self.recovery_time= recovery_time
        self.failure_count = 0
        self.state = 'CLOSED' #everytime is working do need to open the circuit
        self.opened_at = None

# The True and False values tell Tomato whether it is allowed to send a request to the provider or not.
    def allow_request(self):
        if self.state == 'CLOSED': # cicuit is closed   
            return True 

        elif self.state == 'OPEN':
            if time.time() - self.opened_at >= self.recovery_time:
                self.state = 'HALF_OPEN'    # testing the request when ciccuit was opened and whether the recovert time has elasped
                return True
            
            return False

        if self.state == 'HALF_OPEN':
            return False


    def record_success(self):
        self.failure_count = 0
        self.state = 'CLOSED'
        self.opened_at = None

    def record_failure(self):
        self.failure_count += 1

        if self.failure_count >= self.failure_threshold or self.state == 'HALF_OPEN':
            self.state = 'OPEN'
            self.opened_at = time.time()


