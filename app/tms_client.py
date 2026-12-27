"""Resilient client for the Dellivery TMS sandbox.

Handles what the docs warn about: 30 req/min per key (429 + Retry-After), random 5xx,
pagination, and writes whose response is lost after they were applied (ambiguous failures).
"""
import hashlib
import json
import logging
import random
import threading
import time
from typing import Any, Callable, Iterator

import httpx

log = logging.getLogger("tms")


class TMSError(Exception):
    def __init__(self, msg: str, status: int | None = None, ambiguous: bool = False):
        super().__init__(msg)
        self.status = status
        self.ambiguous = ambiguous  # True when a write may have been applied despite the failure


class RateLimiter:
    """Thread-safe sliding window: at most `rpm` requests in any 60 s."""

    def __init__(self, rpm: int, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.rpm, self.clock, self.sleep = rpm, clock, sleep
        self._lock = threading.Lock()
        self._stamps: list[float] = []

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = self.clock()
                self._stamps = [t for t in self._stamps if now - t < 60]
                if len(self._stamps) < self.rpm:
                    self._stamps.append(now)
                    return
                wait = 60 - (now - self._stamps[0]) + 0.05
            self.sleep(max(wait, 0.05))

    def penalise(self, seconds: float) -> None:
        """After a 429, fill the window so every thread backs off together."""
        with self._lock:
            now = self.clock()
            self._stamps = [now + seconds - 60] * self.rpm


_limiters: dict[tuple[str, str], RateLimiter] = {}
_limiters_lock = threading.Lock()


def limiter_for(base_url: str, api_key: str, rpm: int, **kw) -> RateLimiter:
    """One limiter per API key, shared across all requests in this process."""
    with _limiters_lock:
        k = (base_url, api_key)
        if k not in _limiters:
            _limiters[k] = RateLimiter(rpm, **kw)
        return _limiters[k]


def items_of(data: Any) -> list[dict]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("items", "data", "results", "ndrs", "events"):
            if isinstance(data.get(k), list):
                return data[k]
    return []


def default_idem_key(awb: str, action: str, payload: dict) -> str:
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{awb}|{action}|{body}".encode()).hexdigest()[:40]


class TMSClient:
    def __init__(self, base_url: str, api_key: str, *, rpm: int = 24, max_attempts: int = 5,
                 timeout: float = 10.0, transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 limiter: RateLimiter | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.max_attempts = max_attempts
        self.sleep = sleep
        self.limiter = limiter or limiter_for(self.base_url, api_key, rpm, sleep=sleep)
        self.http = httpx.Client(base_url=self.base_url, timeout=timeout, transport=transport,
                                 headers={"Authorization": f"Bearer {api_key}"})

    # ---------- core request with retry / backoff ----------
    def _backoff(self, attempt: int) -> float:
        return min(0.5 * (2 ** attempt), 8.0) * (0.5 + random.random())

    def request(self, method: str, path: str, *, params: dict | None = None,
                json_body: dict | None = None, idem_key: str | None = None) -> Any:
        headers = {"Idempotency-Key": idem_key} if idem_key else {}
        is_write = method.upper() != "GET"
        ambiguous = False
        last = "no attempt made"
        for attempt in range(self.max_attempts):
            self.limiter.acquire()
            try:
                r = self.http.request(method, path, params=params, json=json_body, headers=headers)
            except httpx.HTTPError as e:  # timeout / connection reset: the write may or may not have landed
                ambiguous = ambiguous or is_write
                last = f"network error {type(e).__name__}"
                self.sleep(self._backoff(attempt))
                continue
            if r.status_code == 429:  # rejected before processing: safe to retry
                wait = float(r.headers.get("Retry-After", "1") or 1)
                self.limiter.penalise(wait)
                last = "429 rate limited"
                self.sleep(wait)
                continue
            if r.status_code >= 500:
                ambiguous = ambiguous or is_write
                last = f"HTTP {r.status_code}"
                self.sleep(self._backoff(attempt))
                continue
            if r.status_code >= 400:
                raise TMSError(f"{method} {path} -> HTTP {r.status_code}: {r.text[:200]}", r.status_code)
            if not r.content:
                return {}
            try:
                return r.json()
            except ValueError:
                return {"raw": r.text}
        raise TMSError(f"{method} {path} failed after {self.max_attempts} attempts ({last})",
                       ambiguous=ambiguous)

    # ---------- reads ----------
    def iter_ndr(self, status: str = "open", per_page: int = 50, max_pages: int = 1000) -> Iterator[dict]:
        """Walk every page until next_page is null."""
        page = 1
        for _ in range(max_pages):
            data = self.request("GET", "/v1/ndr", params={"status": status, "page": page, "per_page": per_page})
            yield from items_of(data)
            nxt = data.get("next_page") if isinstance(data, dict) else None
            if not nxt:
                return
            page = nxt if isinstance(nxt, int) else page + 1

    def ndr_for_awb(self, awb: str) -> dict | None:
        for status in (None, "closed"):  # default view first, then closed NDRs
            params = {"awb": awb, **({"status": status} if status else {})}
            items = items_of(self.request("GET", "/v1/ndr", params=params))
            if items:
                return items[0]
        return None

    def shipment(self, awb: str) -> dict:
        return self.request("GET", f"/v1/shipments/{awb}")

    def pincode(self, pincode: str) -> dict | None:
        try:
            return self.request("GET", f"/v1/pincodes/{pincode}")
        except TMSError as e:
            if e.status == 404:
                return None
            raise

    # ---------- idempotent writes ----------
    def _write(self, awb: str, action: str, path: str, payload: dict, idem_key: str | None) -> dict:
        key = idem_key or default_idem_key(awb, action, payload)
        try:
            return self.request("POST", f"/v1/shipments/{awb}/{path}", json_body=payload, idem_key=key)
        except TMSError as e:
            if not e.ambiguous:
                raise
            # The response may have been lost after the TMS applied the write. Look before giving up.
            if self.confirm_applied(awb, action, payload):
                log.info("write %s %s confirmed by read-back", action, awb)
                return {"verified_by_readback": True}
            raise

    def confirm_applied(self, awb: str, action: str, payload: dict) -> bool:
        """Read-back: does the shipment now reflect this write? Uses the documented shipment fields
        (address, payment_mode, next_attempt, opted_out, timeline)."""
        try:
            ship = self.shipment(awb)
        except TMSError:
            return False
        if not isinstance(ship, dict):
            return False
        if action == "opt-out":
            return bool(ship.get("opted_out"))
        if action == "payment-mode":
            return str(ship.get("payment_mode", "")).lower() == "prepaid"
        if action == "address":
            addr = ship.get("address") or {}
            return (str(addr.get("pincode")) == str(payload.get("pincode"))
                    and str(payload.get("line1", "")).lower() in str(addr.get("line1", "")).lower())
        if action == "reattempt":
            nxt = ship.get("next_attempt")
            text = json.dumps(nxt, ensure_ascii=False).lower() if nxt else ""
            return bool(text) and str(payload.get("date")) in text and str(payload.get("slot")) in text
        if action == "rto":
            blob = (json.dumps(ship.get("timeline", []), ensure_ascii=False) + str(ship.get("status", ""))).lower()
            return "rto" in blob
        return False

    def reattempt(self, awb, date, slot, note="", idem_key=None):
        return self._write(awb, "reattempt", "reattempt", {"date": date, "slot": slot, "note": note}, idem_key)

    def update_address(self, awb, line1, landmark, city, pincode, idem_key=None):
        return self._write(awb, "address", "address",
                           {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode}, idem_key)

    def set_prepaid(self, awb, idem_key=None):
        return self._write(awb, "payment-mode", "payment-mode", {"mode": "prepaid"}, idem_key)

    def rto(self, awb, reason, idem_key=None):
        return self._write(awb, "rto", "rto", {"reason": reason}, idem_key)

    def opt_out(self, awb, idem_key=None):
        return self._write(awb, "opt-out", "opt-out", {}, idem_key)
