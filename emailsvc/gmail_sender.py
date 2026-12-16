"""Real provider: Gmail SMTP. Same methods as FakeSES, so the worker does not change."""
import smtplib
import ssl
from email.message import EmailMessage

from .ses_fake import (LookupUnavailable, MessageRejected, SESTimeout,
                       ServiceUnavailable, ThrottlingError)


class GmailSender:
    def __init__(self, user, password, timeout=20):
        if not user or not password:
            raise ValueError("set GMAIL_USER and GMAIL_APP_PASSWORD in .env")
        self.user, self.password = user, password.replace(" ", "")
        self.timeout = timeout
        self.delivered = []   # message ids Gmail accepted from this process

    def send(self, message_id, to, subject, body, html=None):
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.user, to, subject
        msg["Message-ID"] = f"<{message_id}@email-notification-demo>"
        msg.set_content(body)
        if html:
            msg.add_alternative(html, subtype="html")

        # Phase 1: connect + login. Nothing has been sent, so retry is safe.
        try:
            smtp = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=self.timeout,
                                    context=ssl.create_default_context())
        except OSError as e:
            raise ServiceUnavailable(f"cannot connect to Gmail: {e}") from e
        try:
            try:
                smtp.login(self.user, self.password)
            except smtplib.SMTPAuthenticationError as e:
                raise MessageRejected("Gmail login failed: check GMAIL_USER and the app password") from e
            except OSError as e:
                raise ServiceUnavailable(f"Gmail login did not finish: {e}") from e

            # Phase 2: send. A lost reply here means UNKNOWN, not failed.
            try:
                smtp.send_message(msg)
            except smtplib.SMTPRecipientsRefused as e:
                raise MessageRejected(f"recipient refused: {to}") from e
            except smtplib.SMTPResponseException as e:
                if 400 <= e.smtp_code < 500:
                    raise ThrottlingError(f"Gmail {e.smtp_code}") from e
                raise MessageRejected(f"Gmail {e.smtp_code}: {e.smtp_error!r}") from e
            except OSError as e:
                raise SESTimeout(f"no reply from Gmail: {e}") from e
        finally:
            smtp.close()
        self.delivered.append(message_id)
        return message_id

    def lookup(self, message_id):
        """SMTP has no status API, so the reconciler falls back to its
        'cannot tell' rule (transactional: resend, marketing: skip)."""
        if message_id in self.delivered:
            return "sent"
        raise LookupUnavailable("Gmail SMTP has no lookup")

    def drain_events(self):
        return []             # no bounce webhooks over SMTP
