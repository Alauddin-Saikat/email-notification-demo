class OrdersService:
    def __init__(self, email):
        self.email = email

    def mark_shipped(self, order_id, name, to):
        self.email.send(to, "order_shipped",
                        {"name": name, "order_id": order_id,
                         "tracking_url": f"https://track.example.com/{order_id}"},
                        request_id=f"shipped-{order_id}")

    def send_promo(self, to):
        # marketing example with a typo'd template name -> rejected, not lost silently
        self.email.send(to, "summer_promo", {}, kind="marketing")
