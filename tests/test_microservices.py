import pytest

from emailsvc.system import System
from emailsvc.templates import TemplateError, render
from services.auth_service import AuthService
from services.billing_service import BillingService
from services.orders_service import OrdersService


def test_template_renders_subject_text_and_html():
    subject, text, html = render("invoice", {"name": "Sam", "invoice_no": "INV-7",
                                             "amount": "$10", "due_date": "1 Jan"})
    assert subject == "Invoice INV-7 for $10"
    assert "INV-7" in text and "<b>INV-7</b>" in html


def test_template_missing_variable_and_unknown_template():
    with pytest.raises(TemplateError, match="missing variables: amount"):
        render("invoice", {"name": "a", "invoice_no": "1", "due_date": "x"})
    with pytest.raises(TemplateError, match="unknown template"):
        render("nope", {})


def test_template_escapes_html_in_values():
    _, text, html = render("welcome", {"name": "<script>x</script>", "login_url": "u"})
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<script>" in text   # plain text is not escaped


def test_three_services_use_the_email_service_through_the_broker():
    s = System()
    AuthService(s.client("auth-service")).register(1, "Ann", "ann@example.com")
    BillingService(s.client("billing-service")).issue_invoice("INV-1", "Bob", "bob@example.com", "$5", "1 Jan")
    OrdersService(s.client("orders-service")).mark_shipped("A9", "Cy", "cy@example.com")
    s.run()
    assert s.store.counts_by_source() == {"auth-service": {"sent": 1},
                                          "billing-service": {"sent": 1},
                                          "orders-service": {"sent": 1}}
    assert len(s.ses.delivered) == 3


def test_caller_retry_with_same_request_id_sends_once():
    s = System()
    billing = BillingService(s.client("billing-service"))
    for _ in range(3):   # caller timed out and retried twice
        billing.issue_invoice("INV-1", "Bob", "bob@example.com", "$5", "1 Jan")
    s.run()
    assert len(s.ses.delivered) == 1 and s.store.counts() == {"sent": 1}


def test_invalid_requests_go_to_dead_letter_with_reason():
    s = System()
    OrdersService(s.client("orders-service")).send_promo("x@example.com")      # unknown template
    s.client("auth-service").send("not-an-email", "welcome", {"name": "A", "login_url": "u"})
    s.client("auth-service").send("a@example.com", "welcome", {"name": "A"})   # missing var
    s.run()
    reasons = [j["error"] for j in s.queue.dead_jobs()]
    assert len(reasons) == 3 and s.ses.delivered == []
    assert any("unknown template" in r for r in reasons)
    assert any("bad address" in r for r in reasons)
    assert any("missing variables" in r for r in reasons)


def test_client_emails_still_get_all_reliability_features():
    s = System()
    s.ses.script("timeout_after_accept")
    AuthService(s.client("auth-service")).forgot_password(1, "Ann", "ann@bounce.test", "tok")
    s.run()
    assert len(s.ses.delivered) == 1             # timeout -> reconciled, no duplicate
    AuthService(s.client("auth-service")).forgot_password(1, "Ann", "ann@bounce.test", "tok2")
    s.run()
    assert len(s.ses.delivered) == 1             # address bounced earlier -> suppressed
