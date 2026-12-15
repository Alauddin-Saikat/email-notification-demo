class BillingService:
    def __init__(self, email):
        self.email = email

    def issue_invoice(self, invoice_no, name, to, amount, due_date):
        self.email.send(to, "invoice", {"name": name, "invoice_no": invoice_no,
                                        "amount": amount, "due_date": due_date},
                        request_id=f"invoice-{invoice_no}")
