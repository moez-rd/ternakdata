"""A small shop's REST API, standing in for a user's own system. Standard library only.

Every request needs `Authorization: Bearer shop-api-example`. The data is generated, not
random: every start has the same shop. It lives in memory, so a restart starts it over.

    GET  /v1/me                     who is calling: the check path
    GET  /v1/customers?page=N       {"data": [...], "next": url or null}, 20 per page
    GET  /v1/products?offset&limit  {"items": [...], "total": n}
    GET  /v1/orders?updated_since&page=N
                                    {"data": [...], "next": ...}: orders changed since then
    GET  /v1/orders/{id}/items      [...]: the order's lines
    POST /v1/simulate               adds orders and moves some further, as a day would
"""

import json
import random
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

TOKEN = "shop-api-example"
PAGE_SIZE = 20
START = datetime(2026, 11, 1, tzinfo=UTC)
CITIES = ["Bandung", "Bogor", "Jakarta", "Malang", "Semarang", "Surabaya", "Yogyakarta"]
STATUSES = ["placed", "paid", "shipped", "delivered"]
PRODUCTS = [
    ("Kecap manis 600 ml", 28000),
    ("Sambal terasi", 18500),
    ("Beras pandan wangi 5 kg", 79000),
    ("Gula aren 500 g", 32000),
    ("Kopi robusta 250 g", 45000),
    ("Teh melati 50 sachet", 15000),
    ("Minyak kelapa 1 l", 38000),
    ("Kerupuk udang 250 g", 22000),
    ("Tempe 500 g", 9000),
    ("Bumbu rendang", 12500),
    ("Santan 200 ml", 7500),
    ("Mie telur 1 kg", 26000),
]


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class Shop:
    def __init__(self) -> None:
        self.rng = random.Random(7)
        self.lock = threading.Lock()
        self.clock = START
        self.customers = [
            {
                "id": n,
                "name": f"Customer {n}",
                "address": {"city": self.rng.choice(CITIES), "country": "ID"},
                "updated_at": stamp(START + timedelta(hours=n)),
            }
            for n in range(1, 51)
        ]
        self.products = [
            {"id": n, "name": name, "price": price}
            for n, (name, price) in enumerate(PRODUCTS, start=1)
        ]
        self.orders: list[dict] = []
        self.items: dict[int, list[dict]] = {}
        for _ in range(200):
            self._place(self._tick(minutes=self.rng.randint(5, 180)))
        for order in self.rng.sample(self.orders, 150):
            self._advance(order, self.rng.randint(1, 3))

    def _tick(self, minutes: int = 1) -> datetime:
        self.clock += timedelta(minutes=minutes)
        return self.clock

    def _place(self, at: datetime) -> None:
        order_id = len(self.orders) + 1
        lines = [
            {
                "line_no": line,
                "product_id": product["id"],
                "quantity": self.rng.randint(1, 5),
                "unit_price": product["price"],
            }
            for line, product in enumerate(
                self.rng.sample(self.products, self.rng.randint(1, 4)), start=1
            )
        ]
        self.items[order_id] = lines
        self.orders.append(
            {
                "id": order_id,
                "customer_id": self.rng.randint(1, len(self.customers)),
                "status": "placed",
                "total": sum(line["quantity"] * line["unit_price"] for line in lines),
                "ordered_at": stamp(at),
                "updated_at": stamp(at),
            }
        )

    def _advance(self, order: dict, steps: int) -> None:
        index = STATUSES.index(order["status"])
        order["status"] = STATUSES[min(index + steps, len(STATUSES) - 1)]
        order["updated_at"] = stamp(self._tick())

    def simulate(self) -> dict:
        """A day in the shop: 10 new orders, 20 orders one status further."""
        with self.lock:
            self.clock = max(self.clock, datetime.now(UTC).replace(microsecond=0))
            for _ in range(10):
                self._place(self._tick())
            open_orders = [o for o in self.orders if o["status"] != STATUSES[-1]]
            for order in self.rng.sample(open_orders, min(20, len(open_orders))):
                self._advance(order, 1)
            return {"orders": len(self.orders), "now": stamp(self.clock)}


SHOP = Shop()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if not self._signed_in():
            return
        url = urlsplit(self.path)
        query = {key: values[-1] for key, values in parse_qs(url.query).items()}
        parts = url.path.strip("/").split("/")
        with SHOP.lock:
            match parts:
                case ["v1", "me"]:
                    self._send(200, {"name": "Ternakdata", "scopes": ["read"]})
                case ["v1", "customers"]:
                    self._send(200, self._page(url.path, query, SHOP.customers))
                case ["v1", "products"]:
                    offset, limit = int(query.get("offset", 0)), int(query.get("limit", 5))
                    rows = SHOP.products[offset : offset + limit]
                    self._send(200, {"items": rows, "total": len(SHOP.products)})
                case ["v1", "orders"]:
                    since = query.get("updated_since", "")
                    changed = sorted(
                        (o for o in SHOP.orders if o["updated_at"] >= since),
                        key=lambda o: (o["updated_at"], o["id"]),
                    )
                    self._send(200, self._page(url.path, query, changed))
                case ["v1", "orders", order_id, "items"] if order_id.isdigit():
                    if int(order_id) not in SHOP.items:
                        self._send(404, {"error": f"no order {order_id}"})
                    else:
                        self._send(200, SHOP.items[int(order_id)])
                case _:
                    self._send(404, {"error": f"no such path: {url.path}"})

    def do_POST(self) -> None:
        if not self._signed_in():
            return
        if urlsplit(self.path).path == "/v1/simulate":
            self._send(200, SHOP.simulate())
        else:
            self._send(404, {"error": "POST only to /v1/simulate"})

    def _signed_in(self) -> bool:
        if self.headers.get("Authorization") == f"Bearer {TOKEN}":
            return True
        self._send(401, {"error": "send Authorization: Bearer <token>"})
        return False

    def _page(self, path: str, query: dict[str, str], rows: list[dict]) -> dict:
        """One page of `rows`, and the full URL of the next one (null on the last)."""
        page = max(int(query.get("page", 1)), 1)
        start = (page - 1) * PAGE_SIZE
        next_url = None
        if start + PAGE_SIZE < len(rows):
            host = self.headers.get("Host", "127.0.0.1")
            next_url = f"http://{host}{path}?{urlencode(query | {'page': str(page + 1)})}"
        return {"data": rows[start : start + PAGE_SIZE], "next": next_url}

    def _send(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
