"""A fictional parcel-tracking search API with the habits that make real ones lose records.

`search(params)` returns (http_status, body), the same pair a client gets over HTTP.
"""

import json
import random
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

STATUSES = ("created", "in_transit", "delivered", "returned")
DEPOTS = ("lyon", "lille", "nantes")
MAX_PER_PAGE = 100


@dataclass(frozen=True)
class Parcel:
    id: int
    created_at: int  # seconds
    status: str
    depot: str


def make_parcels(count: int = 6000, horizon: int = 100_000, seed: int = 3) -> list[Parcel]:
    rng = random.Random(seed)
    return [Parcel(i, rng.randrange(horizon), rng.choice(STATUSES), rng.choice(DEPOTS)) for i in range(1, count + 1)]


@dataclass
class ParcelAPI:
    parcels: list[Parcel]
    window: int = 1000  # results past this offset cannot be read
    failure_rate: float = 0.0  # share of calls answered 429 or 503
    hidden: set[int] = field(default_factory=set)  # removed after paging, so some pages come back short
    ignored: set[str] = field(default_factory=set)  # filters silently not applied
    delete_on_call: dict[int, int] = field(default_factory=dict)  # call number -> how many early records vanish
    seed: int = 11
    calls: int = 0

    def __post_init__(self):
        self._rng = random.Random(self.seed)
        self.parcels = sorted(self.parcels, key=lambda p: (p.created_at, p.id))
        self.deleted: set[int] = set()

    def visible_ids(self) -> set[int]:
        """Ground truth for the benchmark: every record a perfect client could return."""
        return {p.id for p in self.parcels} - self.hidden - self.deleted

    def search(self, params: dict) -> tuple[int, dict]:
        self.calls += 1
        if count := self.delete_on_call.get(self.calls):
            gone, self.parcels = self.parcels[:count], self.parcels[count:]
            self.deleted |= {p.id for p in gone}
        if self._rng.random() < self.failure_rate:
            return self._rng.choice([429, 503]), {"error": "try again"}

        page, per_page = int(params.get("page", 1)), min(int(params.get("per_page", 25)), MAX_PER_PAGE)
        start = (page - 1) * per_page
        if start >= self.window:
            return 400, {"error": "result window exceeded"}

        def active(name):
            return name in params and name not in self.ignored

        rows = [
            p
            for p in self.parcels
            if (not active("since") or p.created_at >= int(params["since"]))
            and (not active("until") or p.created_at < int(params["until"]))
            and (not active("status") or p.status == params["status"])
            and (not active("depot") or p.depot == params["depot"])
        ]
        chunk = rows[start : min(start + per_page, self.window)]
        return 200, {"items": [vars(p) for p in chunk if p.id not in self.hidden]}


def serve(api: ParcelAPI, port: int = 0) -> ThreadingHTTPServer:
    """Expose the API on localhost. Call `serve_forever` on the result, then `shutdown`."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, body = api.search(dict(parse_qsl(urlsplit(self.path).query)))
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
