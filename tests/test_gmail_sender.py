import smtplib

import pytest

from emailsvc.gmail_sender import GmailSender
from emailsvc.ses_fake import MessageRejected, SESTimeout
from emailsvc.system import System


def fake_smtp(monkeypatch, login_error=None, send_error=None):
    sent = []

    class SMTP:
        def __init__(self, *a, **k): pass
        def login(self, user, password):
            if login_error:
                raise login_error
        def send_message(self, msg):
            if send_error:
                raise send_error
            sent.append(msg)
        def close(self): pass

    monkeypatch.setattr(smtplib, "SMTP_SSL", SMTP)
    return sent


def test_gmail_goes_through_the_whole_pipeline(monkeypatch):
    sent = fake_smtp(monkeypatch)
    s = System(ses=GmailSender("me@gmail.com", "abcd efgh"))
    s.client("auth").send("you@example.com", "welcome", {"name": "A", "login_url": "https://x"})
    s.run()
    assert s.store.counts() == {"sent": 1}
    assert sent[0]["To"] == "you@example.com" and sent[0]["From"] == "me@gmail.com"


@pytest.mark.parametrize("kwargs, expected", [
    ({"login_error": smtplib.SMTPAuthenticationError(535, b"bad")}, MessageRejected),
    ({"send_error": TimeoutError()}, SESTimeout),
])
def test_gmail_errors_map_to_worker_errors(monkeypatch, kwargs, expected):
    fake_smtp(monkeypatch, **kwargs)
    with pytest.raises(expected):
        GmailSender("me@gmail.com", "pw").send("id1", "you@example.com", "s", "b")
