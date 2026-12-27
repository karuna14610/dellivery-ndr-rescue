"""In-process fake of the Dellivery TMS (same endpoints and failure modes as the sandbox docs)."""
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

IST = ZoneInfo("Asia/Kolkata")
SERVICEABLE = {"600042", "560001", "400001", "110001"}


class MockTMS:
    def __init__(self, today: date):
        self.today = today
        self.events: list[dict] = []
        self.ship: dict[str, dict] = {}
        self.idem: dict[str, tuple[int, dict]] = {}
        self.writes: list[tuple[str, str, dict]] = []  # applied writes only
        self.calls = 0
        self.fail_reads = 0          # next N GETs return 500
        self.fail_writes = 0         # next N writes return 500 WITHOUT applying
        self.lose_response_once = 0  # next N writes are applied, then answer 500
        self.always_fail_writes = False
        self.rate_limit_once = False

    def add(self, awb, reason, language="en", name="Asha", city="Chennai"):
        ev = {"awb": awb, "reason_code": reason, "language": language, "customer_name": name, "city": city,
              "status": "open"}
        self.events.append(ev)
        self.ship[awb] = {"awb": awb, "status": "ndr", "timeline": [], "payment_mode": "cod"}
        return ev

    def transport(self):
        return httpx.MockTransport(self.handle)

    # ---- request handling
    def handle(self, req: httpx.Request) -> httpx.Response:
        self.calls += 1
        path = req.url.path
        if self.rate_limit_once and req.method == "GET":
            self.rate_limit_once = False
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": "rate limited"})
        if req.method == "GET":
            if self.fail_reads > 0:
                self.fail_reads -= 1
                return httpx.Response(500, json={"error": "boom"})
            return self.get(req, path)
        return self.post(req, path)

    def get(self, req, path):
        q = dict(req.url.params)
        if path == "/v1/ndr":
            items = list(self.events)
            if "awb" in q:
                items = [e for e in items if e["awb"] == q["awb"]]
            else:
                items = [e for e in items if e["status"] == q.get("status", "open")]
            per = int(q.get("per_page", 50))
            page = int(q.get("page", 1))
            chunk = items[(page - 1) * per: page * per]
            nxt = page + 1 if page * per < len(items) else None
            return httpx.Response(200, json={"items": chunk, "page": page, "next_page": nxt})
        if path.startswith("/v1/shipments/"):
            awb = path.rsplit("/", 1)[1]
            if awb not in self.ship:
                return httpx.Response(404, json={"error": "not found"})
            return httpx.Response(200, json=self.ship[awb])
        if path.startswith("/v1/pincodes/"):
            pin = path.rsplit("/", 1)[1]
            if pin in SERVICEABLE:
                return httpx.Response(200, json={"pincode": pin, "serviceable": True})
            if pin == "999999":
                return httpx.Response(200, json={"pincode": pin, "serviceable": False})
            return httpx.Response(404, json={"error": "unknown pincode"})
        return httpx.Response(404)

    def post(self, req, path):
        parts = path.strip("/").split("/")  # v1 shipments {awb} {action}
        awb, action = parts[2], parts[3]
        key = req.headers.get("Idempotency-Key")
        body = json.loads(req.content or b"{}")
        if key and key in self.idem:  # replay: return the original answer, apply nothing
            code, resp = self.idem[key]
            return httpx.Response(code, json=resp)
        if self.always_fail_writes:
            return httpx.Response(500, json={"error": "down"})
        if self.fail_writes > 0:
            self.fail_writes -= 1
            return httpx.Response(500, json={"error": "boom"})
        if action == "reattempt":
            d = date.fromisoformat(body["date"])
            if not (self.today <= d <= self.today + timedelta(days=3)) or d.weekday() == 6:
                return httpx.Response(422, json={"error": "date not allowed"})
        resp = {"ok": True, "awb": awb, "action": action}
        self.writes.append((awb, action, body))
        self.ship[awb]["timeline"].append({"action": action, **body})
        if action == "payment-mode":
            self.ship[awb]["payment_mode"] = body["mode"]
        if key:
            self.idem[key] = (200, resp)
        if self.lose_response_once > 0:
            self.lose_response_once -= 1
            return httpx.Response(500, json={"error": "response lost"})
        return httpx.Response(200, json=resp)

    def applied(self, action):
        return [w for w in self.writes if w[1] == action]
