"""Front door of the email microservice.

Other microservices publish an *email request* to the broker. They know nothing
about SES, retries or bounces. A request looks like:

  {"type": "request", "source": "billing-service", "request_id": "inv-1042",
   "to": "a@b.com", "template": "invoice", "data": {...}, "kind": "transactional"}

Intake validates it, renders the template, stores it (status=queued) and
enqueues the send job. Bad requests go to the dead-letter queue with a reason.
`request_id` is the caller's idempotency key: if a caller retries, we do not
create a second email.
"""
import re

from .templates import TemplateError, render

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Intake:
    def __init__(self, store, queue, log=lambda *a, **k: None):
        self.store, self.queue, self.log = store, queue, log

    def accept(self, req):
        """Returns message id. Raises ValueError / TemplateError if invalid."""
        if not EMAIL_RE.match(req.get("to", "")):
            raise ValueError(f"bad address '{req.get('to')}'")
        subject, text, html = render(req.get("template", ""), req.get("data", {}))
        source = req.get("source", "unknown")
        key = f"{source}:{req['request_id']}" if req.get("request_id") else None
        mid, created = self.store.create(
            req["to"], subject, text, req.get("kind", "transactional"),
            html=html, source=source, template=req["template"], dedupe_key=key)
        if created:
            self.queue.push({"type": "send", "id": mid})
        return mid, created

    def handle(self, job):
        """Called by the worker for a {"type": "request"} job."""
        try:
            mid, created = self.accept(job)
        except (ValueError, TemplateError, KeyError) as e:
            self.queue.push_dead({**job, "error": str(e)})
            self.log("rejected", source=job.get("source"), why=e)
            return
        self.log("accepted" if created else "duplicate",
                 source=job.get("source"), template=job.get("template"), id=mid[:6])
