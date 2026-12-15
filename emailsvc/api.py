"""HTTP API (stdlib only). POST /send, GET /messages/<id>, GET /templates, POST /sns."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .bounce import handle_sns
from .intake import Intake
from .templates import TEMPLATES, TemplateError, required_vars


def make_handler(store, queue):
    class H(BaseHTTPRequestHandler):
        def _json(self, code, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

        def do_POST(self):
            body = self._body()
            if self.path == "/send":
                # HTTP is a second way in; other services normally publish to RabbitMQ.
                try:
                    mid, created = Intake(store, queue).accept({"source": "http", **body})
                except (ValueError, TemplateError, KeyError) as e:
                    return self._json(400, {"error": str(e)})
                return self._json(202, {"id": mid, "status": "queued", "duplicate": not created})
            if self.path == "/sns":
                return self._json(200, {"suppressed": handle_sns(body, store)})
            self._json(404, {"error": "not found"})

        def do_GET(self):
            if self.path.startswith("/messages/"):
                m = store.get(self.path.rsplit("/", 1)[1])
                if m:
                    return self._json(200, {k: m[k] for k in ("id", "to_addr", "status", "attempts", "last_error")})
            if self.path == "/templates":
                return self._json(200, {n: required_vars(n) for n in TEMPLATES})
            if self.path == "/health":
                return self._json(200, {"ok": True})
            self._json(404, {"error": "not found"})

        def log_message(self, *a):
            pass

    return H


def serve(store, queue, port=8000):
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(store, queue)).serve_forever()
