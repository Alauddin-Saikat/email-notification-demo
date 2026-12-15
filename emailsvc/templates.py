"""Email templates. Callers send a template NAME + data, never raw HTML.
Why: one place to change wording/branding, callers cannot send malformed
emails, and every service gets the same layout."""
import html
import re


class TemplateError(Exception): ...


LAYOUT = ("<html><body style='font-family:Arial,sans-serif'>"
          "<h2>{title}</h2>{body}"
          "<hr><small>Sent by Example Platform. Do not reply.</small></body></html>")

# name -> (subject, text body, html body). {placeholders} are required variables.
TEMPLATES = {
    "welcome": (
        "Welcome to Example, {name}!",
        "Hi {name},\nYour account is ready. Log in here: {login_url}",
        "<p>Hi {name},</p><p>Your account is ready. <a href='{login_url}'>Log in</a></p>"),
    "password_reset": (
        "Reset your password",
        "Hi {name},\nUse this link within 30 minutes: {reset_url}",
        "<p>Hi {name},</p><p><a href='{reset_url}'>Reset password</a> (valid 30 min)</p>"),
    "invoice": (
        "Invoice {invoice_no} for {amount}",
        "Hi {name},\nInvoice {invoice_no}, amount {amount}, due {due_date}.",
        "<p>Hi {name},</p><p>Invoice <b>{invoice_no}</b>: {amount}, due {due_date}.</p>"),
    "order_shipped": (
        "Your order {order_id} has shipped",
        "Hi {name},\nOrder {order_id} is on its way. Track: {tracking_url}",
        "<p>Hi {name},</p><p>Order {order_id} is on its way. <a href='{tracking_url}'>Track it</a></p>"),
}


def required_vars(name):
    return sorted(set(re.findall(r"{(\w+)}", "".join(TEMPLATES[name][:3]))))


def render(name, data):
    """Returns (subject, text, html). Raises TemplateError on unknown template
    or missing variables. HTML values are escaped (no HTML injection)."""
    if name not in TEMPLATES:
        raise TemplateError(f"unknown template '{name}'")
    missing = [v for v in required_vars(name) if v not in data]
    if missing:
        raise TemplateError(f"template '{name}' missing variables: {', '.join(missing)}")
    subject, text, body_html = TEMPLATES[name]
    safe = {k: html.escape(str(v)) for k, v in data.items()}
    plain = {k: str(v) for k, v in data.items()}
    return (subject.format(**plain), text.format(**plain),
            LAYOUT.format(title=html.escape(subject.format(**plain)), body=body_html.format(**safe)))
