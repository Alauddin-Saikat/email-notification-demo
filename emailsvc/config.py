"""Picks the email provider from environment variables (optionally from .env)."""
import os


def load_env(path=".env"):
    """Minimal KEY=value reader. Real environment variables win."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def make_sender():
    """None means: use the default FakeSES."""
    provider = os.environ.get("EMAIL_PROVIDER", "fake").lower()
    if provider == "fake":
        return None
    if provider == "gmail":
        from .gmail_sender import GmailSender
        return GmailSender(os.environ.get("GMAIL_USER"), os.environ.get("GMAIL_APP_PASSWORD"))
    raise ValueError(f"unknown EMAIL_PROVIDER '{provider}'")
