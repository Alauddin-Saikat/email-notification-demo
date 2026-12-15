class AuthService:
    def __init__(self, email):
        self.email = email

    def register(self, user_id, name, to):
        # ...create the user in the auth database, then:
        self.email.send(to, "welcome", {"name": name, "login_url": "https://app.example.com/login"},
                        request_id=f"welcome-{user_id}")

    def forgot_password(self, user_id, name, to, token):
        self.email.send(to, "password_reset",
                        {"name": name, "reset_url": f"https://app.example.com/reset?t={token}"},
                        request_id=f"reset-{user_id}-{token}")
