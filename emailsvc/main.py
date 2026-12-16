"""Docker entrypoint:  python -m emailsvc.main api | worker"""
import os
import sys
import time

from .api import serve
from .clock import Clock
from .config import make_sender
from .queue import RabbitQueue
from .store import Store
from .system import System


def connect_with_retry():
    url = os.environ.get("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/%2F")
    for _ in range(30):                      # broker may still be starting
        try:
            return RabbitQueue(url)
        except Exception:
            time.sleep(2)
    raise SystemExit("cannot reach RabbitMQ")


def main(role):
    clock = Clock()
    queue = connect_with_retry()
    store = Store(clock, os.environ.get("DB_PATH", "/data/email.db"))
    if role == "api":
        return serve(store, queue, int(os.environ.get("PORT", "8000")))
    sysm = System(clock=clock, queue=queue, store=store, ses=make_sender(),
                  rate=float(os.environ.get("SES_RATE", "4.5")),
                  check_delay=float(os.environ.get("CHECK_DELAY", "30")),
                  log=lambda line: print(line, flush=True))
    last_sweep = 0
    while True:
        did = sysm.worker.step()
        sysm.deliver_sns()
        if clock.now() - last_sweep > 60:
            sysm.reconciler.sweep()
            last_sweep = clock.now()
        if not did:
            time.sleep(0.2)


if __name__ == "__main__":
    main(sys.argv[1])
