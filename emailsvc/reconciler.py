"""Answers: 'we timed out, did SES send it or not?'  (interview Q1)

Rule: a timeout means UNKNOWN, not failed. Look it up by OUR message id.
  found      -> mark sent, never resend
  not found  -> safe to retry
  can't tell -> decide by business risk: transactional (OTP, reset) resend,
                marketing skip. A duplicate beats a missing password reset.
"""
from .ses_fake import LookupUnavailable


class Reconciler:
    def __init__(self, store, ses, queue, clock, max_attempts=5,
                 stale_after=600, log=lambda *a, **k: None):
        self.store, self.ses, self.queue, self.clock = store, ses, queue, clock
        self.max_attempts, self.stale_after, self.log = max_attempts, stale_after, log

    def check(self, mid):
        m = self.store.get(mid)
        if m is None or m["status"] not in ("unknown", "sending"):
            return  # a webhook or another worker already settled it
        try:
            answer = self.ses.lookup(mid)
        except LookupUnavailable:
            if m["kind"] == "transactional":
                self.log("reconcile", id=mid[:6], result="cannot_tell -> resend (transactional)")
                return self._resend(m)
            self.store.set_status(mid, "skipped_unknown")
            self.log("reconcile", id=mid[:6], result="cannot_tell -> skip (marketing)")
            return
        if answer == "sent":
            self.store.set_status(mid, "sent")
            self.log("reconcile", id=mid[:6], result="SES has it -> mark sent, no resend")
        else:
            self.log("reconcile", id=mid[:6], result="SES never got it -> resend")
            self._resend(m)

    def _resend(self, m):
        if m["attempts"] >= self.max_attempts:
            self.store.set_status(m["id"], "dead", "retry limit after unknown")
            self.queue.push_dead({"type": "send", "id": m["id"]})
        else:
            self.store.set_status(m["id"], "queued")
            self.queue.push({"type": "send", "id": m["id"]})

    def sweep(self):
        """Safety net, runs every minute: find messages stuck in 'unknown' or
        'sending' (worker crashed, delayed check lost) and re-check them.
        Indexed query on (status, updated_at), small batch."""
        cutoff = self.clock.now() - self.stale_after
        ids = self.store.stale(("unknown", "sending"), cutoff)
        for mid in ids:
            self.queue.push({"type": "check", "id": mid})
        return len(ids)
