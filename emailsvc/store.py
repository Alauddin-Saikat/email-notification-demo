"""Message status + suppression list (SQLite here, Postgres in a real system).

Status flow:
  queued -> sending -> sent
                    -> unknown   (timeout: we do NOT know if SES got it)
                    -> queued    (retry after backoff)
                    -> failed    (permanent error, e.g. invalid address)
                    -> dead      (retry limit hit, in dead-letter queue)
  suppressed / skipped_unknown are terminal "we chose not to send".
"""
import sqlite3
import uuid

TERMINAL = {"sent", "failed", "dead", "suppressed", "skipped_unknown"}


class Store:
    def __init__(self, clock, path=":memory:"):
        self.clock = clock
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
              id TEXT PRIMARY KEY, to_addr TEXT, subject TEXT, body TEXT, html TEXT,
              source TEXT, template TEXT, dedupe_key TEXT UNIQUE, kind TEXT, status TEXT, attempts INTEGER DEFAULT 0,
              last_error TEXT, updated_at REAL);
            CREATE INDEX IF NOT EXISTS idx_status_time ON messages(status, updated_at);
            CREATE TABLE IF NOT EXISTS suppression (
              addr TEXT PRIMARY KEY, reason TEXT, at REAL);
            """
        )

    def create(self, to, subject, body, kind="transactional", html=None,
               source=None, template=None, dedupe_key=None):
        """Returns (id, created). Same dedupe_key twice -> existing id, created=False."""
        if dedupe_key:
            row = self.db.execute("SELECT id FROM messages WHERE dedupe_key=?", (dedupe_key,)).fetchone()
            if row:
                return row["id"], False
        mid = uuid.uuid4().hex  # OUR id: used as SES idempotency key / Message-ID
        self.db.execute(
            "INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?,?,0,NULL,?)",
            (mid, to, subject, body, html, source, template, dedupe_key, kind, "queued", self.clock.now()),
        )
        self.db.commit()
        return mid, True

    def get(self, mid):
        return self.db.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone()

    def set_status(self, mid, status, error=None):
        self.db.execute(
            "UPDATE messages SET status=?, last_error=COALESCE(?, last_error), updated_at=? WHERE id=?",
            (status, error, self.clock.now(), mid),
        )
        self.db.commit()

    def start_attempt(self, mid):
        self.db.execute(
            "UPDATE messages SET status='sending', attempts=attempts+1, updated_at=? WHERE id=?",
            (self.clock.now(), mid),
        )
        self.db.commit()

    def stale(self, statuses, older_than):
        q = ",".join("?" * len(statuses))
        rows = self.db.execute(
            f"SELECT id FROM messages WHERE status IN ({q}) AND updated_at < ? LIMIT 100",
            (*statuses, older_than),
        ).fetchall()
        return [r["id"] for r in rows]

    def counts(self):
        rows = self.db.execute("SELECT status, COUNT(*) c FROM messages GROUP BY status")
        return {r["status"]: r["c"] for r in rows}

    def counts_by_source(self):
        rows = self.db.execute("SELECT source, status, COUNT(*) c FROM messages GROUP BY source, status")
        out = {}
        for r in rows:
            out.setdefault(r["source"], {})[r["status"]] = r["c"]
        return out

    def suppress(self, addr, reason):
        self.db.execute(
            "INSERT OR REPLACE INTO suppression VALUES (?,?,?)",
            (addr.lower(), reason, self.clock.now()),
        )
        self.db.commit()

    def is_suppressed(self, addr):
        return self.db.execute(
            "SELECT 1 FROM suppression WHERE addr=?", (addr.lower(),)
        ).fetchone() is not None
