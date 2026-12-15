"""SNS webhook handler: hard bounces and complaints go on the suppression list.
Real flow: SES -> SNS topic -> HTTPS POST /sns -> this function."""
import json


def handle_sns(envelope, store):
    """Returns list of addresses newly suppressed."""
    if envelope.get("Type") != "Notification":   # e.g. SubscriptionConfirmation
        return []
    msg = json.loads(envelope["Message"])
    kind = msg.get("notificationType")
    if kind == "Bounce" and msg["bounce"]["bounceType"] == "Permanent":
        addrs = [r["emailAddress"] for r in msg["bounce"]["bouncedRecipients"]]
        reason = "hard_bounce"
    elif kind == "Complaint":
        addrs = [r["emailAddress"] for r in msg["complaint"]["complainedRecipients"]]
        reason = "complaint"
    else:  # soft bounce: temporary, do not suppress
        return []
    for a in addrs:
        store.suppress(a, reason)
    return addrs
