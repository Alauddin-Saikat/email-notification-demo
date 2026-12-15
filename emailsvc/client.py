"""Tiny client library every microservice imports to use the email service.
It only publishes a message to the broker: no SES code, no retries, no templates."""


class EmailClient:
    def __init__(self, queue, source):
        self.queue, self.source = queue, source

    def send(self, to, template, data, kind="transactional", request_id=None):
        self.queue.push({"type": "request", "source": self.source, "request_id": request_id,
                         "to": to, "template": template, "data": data, "kind": kind})
