"""Acts as three other microservices publishing email requests to RabbitMQ.
    python -m services.run_examples        (needs RabbitMQ; see docker-compose.yml)"""
import os

from emailsvc.client import EmailClient
from emailsvc.queue import RabbitQueue
from services.auth_service import AuthService
from services.billing_service import BillingService
from services.orders_service import OrdersService

q = RabbitQueue(os.environ.get("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/%2F"))
AuthService(EmailClient(q, "auth-service")).register(1, "Ann", "ann@example.com")
BillingService(EmailClient(q, "billing-service")).issue_invoice("INV-1", "Bob", "bob@example.com", "$250", "30 Dec")
OrdersService(EmailClient(q, "orders-service")).mark_shipped("A-77", "Cy", "cy@example.com")
print("published 3 email requests to RabbitMQ")
