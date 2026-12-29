"""A made-up Sazito on this computer (127.0.0.1), answering as the documents and the real orders say: newest first, pages, the
`ids` and `start_date` filters, 200 with nothing for a wrong key on the full list and 401 on the light one. It keeps every request it
got, whatever the method. The real address and a real key never appear in a test."""

import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from api.sazito_client import Conf, SazitoClient

KEY = "fake-key-for-tests-0000"
TOKEN = "fake-webhook-token-0000"


def days_ago(days: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.5Z")


class FakeSazito:
    def __init__(self):
        self.orders: list[dict] = []
        self.requests: list[tuple[str, str, dict]] = []  # (method, path, query)
        self.keys: list[str | None] = []
        self.failures: list[tuple[int, dict, bytes]] = []  # answered one by one, before anything else
        self.ignores_dates = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _any(self):
                fake._answer(self)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _any

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    @property
    def conf(self) -> Conf:
        return Conf(f"http://127.0.0.1:{self._server.server_port}", KEY, TOKEN)

    def client(self, key: str = KEY) -> SazitoClient:
        return SazitoClient(Conf(self.conf.base, key))

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def paths(self) -> list[str]:
        return [path for _, path, _ in self.requests]

    def filters(self, number: int = -1) -> dict:
        return {f["name"]: f["value"] for f in json.loads(self.requests[number][2]["filters"])}

    def _answer(self, handler) -> None:
        parts = urlsplit(handler.path)
        query = {name: values[0] for name, values in parse_qs(parts.query).items()}
        self.requests.append((handler.command, parts.path, query))
        self.keys.append(handler.headers.get("X-API-Key"))
        if self.failures:
            status, headers, body = self.failures.pop(0)
        else:
            headers = {}
            status, answer = self._orders(parts.path, query, handler.headers.get("X-API-Key") == KEY)
            body = json.dumps(answer).encode()
        handler.send_response(status)
        for name, value in {"Content-Length": str(len(body)), **headers}.items():
            handler.send_header(name, value)
        handler.end_headers()
        handler.wfile.write(body)

    def _orders(self, path: str, query: dict, key_is_right: bool) -> tuple[int, dict]:
        if path == "/api/v1/orders/list" and not key_is_right:
            return 401, {"error": "unauthorized", "status": 401}
        found = sorted(self.orders if key_is_right else [], key=lambda o: o["created_at"], reverse=True)
        for wanted in json.loads(query.get("filters", "[]")):
            if wanted["name"] == "ids":
                found = [o for o in found if str(o["id"]) in wanted["value"].split(",")]
            if wanted["name"] == "start_date" and not self.ignores_dates:
                found = [o for o in found if o["created_at"] >= wanted["value"]]
        size, number = int(query.get("page_size", 20)), int(query.get("page_number", 1))
        page = found[(number - 1) * size:number * size]
        return 200, {"result": {"orders": page, "page_number": number, "page_size": size, "total_count": len(found)},
                     "error": "", "error_code": 0, "status": 200}
