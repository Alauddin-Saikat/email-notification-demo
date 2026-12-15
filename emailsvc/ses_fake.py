"""Local fake of AWS SES so everything runs offline.

It behaves like the real thing in the ways that matter for this demo:
  - enforces a max sends/second and raises Throttling when exceeded
  - can accept an email but lose the response (timeout)  <- the Q1 problem
  - supports an idempotency key (our message id) and a lookup-by-id API
  - produces SNS-style bounce / complaint notifications
Swap this class for a boto3 wrapper with the same methods to go real.
"""
import json


class ThrottlingError(Exception): ...
class ServiceUnavailable(Exception): ...
class SESTimeout(Exception): ...
class MessageRejected(Exception): ...   # permanent, e.g. invalid address
class LookupUnavailable(Exception): ...


class FakeSES:
    def __init__(self, clock, max_per_sec=5, idempotent=True):
        self.clock, self.max_per_sec, self.idempotent = clock, max_per_sec, idempotent
        self.delivered = []        # every email SES really accepted (message ids)
        self.throttle_errors = 0
        self.lookup_down = False
        self._window = []          # send timestamps in the last second
        self._script = []          # scripted faults, consumed one per send call
        self._events = []

    def script(self, *faults):
        """faults: 'throttle' | 'unavailable' | 'timeout_after_accept' |
        'timeout_lost' | 'ok'. Each send call consumes one."""
        self._script.extend(faults)

    def send(self, message_id, to, subject, body, html=None):
        fault = self._script.pop(0) if self._script else "ok"
        if fault == "throttle":
            self.throttle_errors += 1
            raise ThrottlingError("Maximum sending rate exceeded")
        if fault == "unavailable":
            raise ServiceUnavailable("503")
        if fault == "timeout_lost":
            raise SESTimeout("timed out (request never arrived)")

        now = self.clock.now()
        self._window = [t for t in self._window if now - t < 1.0]
        if len(self._window) >= self.max_per_sec:
            self.throttle_errors += 1
            raise ThrottlingError("Maximum sending rate exceeded")
        if to.endswith("@invalid.test"):
            raise MessageRejected("Address not verified / invalid")
        self._window.append(now)

        if not (self.idempotent and message_id in self.delivered):
            self.delivered.append(message_id)
            self._maybe_event(message_id, to)
        if fault == "timeout_after_accept":
            raise SESTimeout("timed out (SES accepted it, reply lost)")
        return message_id

    def lookup(self, message_id):
        """Stand-in for SES event log / status API, searched by OUR id."""
        if self.lookup_down:
            raise LookupUnavailable("status API down")
        return "sent" if message_id in self.delivered else "not_found"

    def _maybe_event(self, message_id, to):
        if to.endswith("@bounce.test"):
            body = {"notificationType": "Bounce",
                    "bounce": {"bounceType": "Permanent",
                               "bouncedRecipients": [{"emailAddress": to}]}}
        elif to.endswith("@complain.test"):
            body = {"notificationType": "Complaint",
                    "complaint": {"complainedRecipients": [{"emailAddress": to}]}}
        else:
            return
        body["mail"] = {"messageId": message_id}
        self._events.append({"Type": "Notification", "Message": json.dumps(body)})

    def drain_events(self):
        ev, self._events = self._events, []
        return ev
