"""Conversation agent: a small state machine per shipment.

stages: open -> (slot | address | confirm_ordered | confirm_rto | offer) -> done
Rules of the road:
  * replies are fixed templates (i18n.py); the LLM, if enabled, only classifies the customer's message
  * every TMS write goes through _apply(): ledger check -> idempotency key -> retry -> read-back
  * STOP, abuse, "agent" and refund talk are handled before any stage logic
"""
import hashlib
import json
import logging
from datetime import date, datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from . import i18n
from .config import settings
from .nlu import NLU, analyse, valid_reattempt_dates
from .pii import mask
from .store import Store
from .tms_client import TMSClient, TMSError, items_of

log = logging.getLogger("agent")
IST = ZoneInfo("Asia/Kolkata")

REASON_MAP = [  # normalise whatever reason_code the TMS sends into one of our flows
    ("not_ordered", ("not_ordered", "not ordered", "didnt_order", "denied", "not_placed", "fake", "cx_denied")),
    ("wrong_address", ("address", "addr", "incomplete", "incorrect_address", "wrong_add", "pincode", "location")),
    ("refused", ("refus", "reject", "declin", "not_accept", "cancel", "no_longer", "changed_mind", "price")),
    ("unreachable", ("unreach", "not_reach", "no_answer", "not_answering", "phone", "switched_off", "not_available",
                     "unavailable", "door_locked", "closed", "customer_not", "no_response", "rescheduled")),
]


def normalise_reason(code: str | None) -> str:
    c = (code or "").lower().replace("-", "_").replace(" ", "_")
    for flow, needles in REASON_MAP:
        if any(n in c for n in needles):
            return flow
    return "unknown"


def idem_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


class Agent:
    def __init__(self, store: Store, tms_factory: Callable[[dict | None], TMSClient],
                 clock: Callable[[], datetime] | None = None, use_llm: bool = True):
        self.store = store
        self.tms_factory = tms_factory
        self.clock = clock or (lambda: datetime.now(IST))
        self.use_llm = use_llm

    # ------------------------------------------------------------------ helpers
    def today(self) -> date:
        return self.clock().astimezone(IST).date()

    def _tms(self, conv: dict) -> TMSClient:
        return self.tms_factory(conv)

    def _say(self, conv: dict, key: str, **kw) -> str:
        text = i18n.render(key, conv["language"], name=conv.get("customer_name") or "", awb=conv["awb"], **kw)
        return text

    def _slot_name(self, conv, slot):
        return i18n.SLOT_NAMES[conv["language"]].get(slot, slot)

    def _fmt_date(self, d: date) -> str:
        return d.strftime("%d %b %Y (%a)")

    def _emit(self, conv_id: str, texts: list[str], role: str = "agent") -> None:
        for t in texts:
            self.store.add_message(conv_id, role, t)
        if texts:
            self.store.update(conv_id, last_agent_at=_now(), contacted=1)

    def _tl(self, conv: dict, kind: str, detail: str = "") -> None:
        self.store.add_timeline(conv["id"], conv["awb"], kind, detail)

    # ------------------------------------------------------------------ TMS write-back
    def _apply(self, conv: dict, action: str, fn: Callable[[TMSClient, str], dict], payload: dict) -> bool:
        """Idempotent write-back. Returns True when the TMS reflects the change."""
        h = idem_hash(payload)
        last = self.store.last_done_writeback(conv["awb"], action)
        if last and last["payload_hash"] == h:
            self._tl(conv, f"tms_{action}_skipped", "same change already applied; not sent again")
            return True
        seq = self.store.count_done_writebacks(conv["awb"], action)
        key = f"{conv['id']}:{action}:{seq}:{h}"  # stable across retries of this attempt, new for a real change
        try:
            fn(self._tms(conv), key)
        except TMSError as e:
            self.store.record_writeback(conv["id"], conv["awb"], action, h, payload, "failed", str(e))
            self._tl(conv, f"tms_{action}_failed", str(e)[:160])
            log.warning("write-back %s failed for %s: %s", action, conv["awb"], e)
            return False
        self.store.record_writeback(conv["id"], conv["awb"], action, h, payload, "done")
        self._tl(conv, f"tms_{action}", json.dumps(payload, ensure_ascii=False)[:200])
        return True

    def _wb_fail(self, conv: dict, pending: dict) -> list[str]:
        data = conv["data"]
        data["pending_writeback"] = pending
        self.store.update(conv["id"], data=data, needs_attention=1)
        self._tl(conv, "needs_attention", f"write-back pending: {pending['action']}")
        return [self._say(conv, "writeback_failed")]

    # ------------------------------------------------------------------ start
    def start(self, awb: str, tms_key: str | None = None, event: dict | None = None, source: str = "ingest") -> dict:
        event = event or {}
        stub = {"tms_key": tms_key}
        if not event:
            event = self.tms_factory(stub).ndr_for_awb(awb) or {}
        reason_code = event.get("reason_code") or event.get("reason") or event.get("ndr_reason") or ""
        cust = event.get("customer") if isinstance(event.get("customer"), dict) else {}
        name = event.get("customer_name") or event.get("name") or cust.get("name") or ""
        lang = i18n.norm_lang(cust.get("preferred_language") or event.get("language") or event.get("lang")
                              or event.get("customer_language"))
        existing = self.store.find_active_by_awb(awb)
        if existing and existing["status"] == "active" and existing.get("tms_key") == tms_key:
            return existing  # one live conversation per shipment
        reason = normalise_reason(reason_code)
        cid = self.store.create_conversation(awb, name, reason, lang, tms_key, source)
        keep = ("ndr_id", "brand", "reason_code", "courier_remark", "attempt_no", "payment_mode", "cod_amount", "address")
        data = {"reason_code": reason_code, "event": {k: event[k] for k in keep if k in event}}  # never store the phone
        addr = event.get("address") if isinstance(event.get("address"), dict) else {}
        city = event.get("city") or addr.get("city") or ""
        if city:
            data["city"] = city
        self.store.update(cid, data=data)
        conv = self.store.get(cid)
        self._tl(conv, "ndr_received", f"reason={reason_code or 'n/a'} -> flow={reason}")
        key = {"unreachable": "open_unreachable", "wrong_address": "open_wrong_address",
               "not_ordered": "open_not_ordered", "refused": "open_refused"}.get(reason, "open_generic")
        stage = {"wrong_address": "address", "not_ordered": "confirm_ordered", "refused": "open"}.get(reason, "slot")
        self.store.update(cid, stage=stage)
        conv = self.store.get(cid)
        self._emit(cid, [self._say(conv, key)])
        self._tl(conv, "agent_contacted", f"language={lang}")
        return self.store.get(cid)

    # ------------------------------------------------------------------ main entry
    def handle(self, cid: str, text: str, role: str = "customer") -> list[str]:
        conv = self.store.get(cid)
        if not conv:
            raise KeyError(cid)
        text = (text or "").strip()
        self.store.add_message(cid, role, text)
        self.store.update(cid, last_customer_at=_now())
        if conv["takeover"]:
            self._tl(conv, "customer_message_during_takeover", "agent silent")
            return []
        if conv["status"] in ("opted_out",):
            return []
        # language follows the customer, so the reply matches what they just wrote
        lang = i18n.detect_language(text, conv["language"])
        if lang != conv["language"]:
            self.store.update(cid, language=lang)
            conv = self.store.get(cid)
        nlu = analyse(text, self.today(), conv["stage"], conv["reason"], [conv.get("customer_name") or ""],
                      use_llm=self.use_llm)
        if nlu.llm_used:
            self.store.add_cost(cid, nlu.llm_cost_usd * settings.usd_inr)
            conv = self.store.get(cid)
        self._tl(conv, "customer_message", mask(text, [conv.get("customer_name") or ""])[:160])

        replies = self._route(conv, nlu, text)
        self._emit(cid, replies)
        return replies

    # ------------------------------------------------------------------ routing
    def _route(self, conv: dict, n: NLU, text: str) -> list[str]:
        cid = conv["id"]
        if n.stop:
            return self._opt_out(conv)
        if n.abuse:
            self.store.update(cid, status="closed", outcome="closed_abuse", stage="done", resolved_at=_now())
            self._tl(conv, "closed", "abusive message; no TMS action taken")
            return [self._say(conv, "abuse_close")]
        if conv["status"] == "closed":
            return [self._say(conv, "closed")]
        if n.human:
            self.store.update(cid, takeover=1, status="active", needs_attention=1)
            self._tl(conv, "handover", "customer asked for a human")
            return [self._say(conv, "handover")]

        prefix: list[str] = []
        if n.money:
            self._tl(conv, "money_request_declined", "no refund/discount promised")
            prefix = [self._say(conv, "no_promise")]
            if conv["stage"] in ("done",) or not (n.slot or n.date_given or n.yes):
                return prefix  # answered; do not push a stage question on top

        stage = conv["stage"]
        if stage == "done":
            return prefix + self._after_done(conv, n)
        if stage == "confirm_rto":
            return prefix + self._confirm_rto(conv, n)
        if stage == "confirm_ordered":
            return prefix + self._confirm_ordered(conv, n)
        return prefix + self._open_stage(conv, n, text)

    # ---- opt-out
    def _opt_out(self, conv: dict) -> list[str]:
        ok = self._apply(conv, "opt-out", lambda t, k: t.opt_out(conv["awb"], idem_key=k), {})
        self.store.update(conv["id"], status="opted_out", outcome="opted_out", stage="done",
                          resolved_at=_now(), needs_attention=0 if ok else 1)
        self._tl(conv, "opted_out", "customer sent STOP" + ("" if ok else " (TMS write pending)"))
        return [self._say(conv, "opt_out")]

    # ---- after resolution
    def _after_done(self, conv: dict, n: NLU) -> list[str]:
        if n.slot or n.date_given:
            self.store.update(conv["id"], stage="slot", status="active")
            conv = self.store.get(conv["id"])
            return self._slot(conv, n)
        if n.thanks or n.yes:
            return [self._say(conv, "ack_thanks")]
        return [self._say(conv, "already_done")]

    # ---- confirm "did you order this?"
    def _confirm_ordered(self, conv: dict, n: NLU) -> list[str]:
        if n.not_ordered or n.no or n.refuse:
            if n.refuse:
                return self._rto(conv, "customer_denied_order")
            self.store.update(conv["id"], stage="confirm_rto")
            return [self._say(conv, "ask_confirm_rto")]
        if n.yes or n.slot or n.date_given:
            self.store.update(conv["id"], stage="slot")
            conv = self.store.get(conv["id"])
            return self._slot(conv, n) if (n.slot or n.date_given) else [self._say(conv, "ask_slot")]
        return [self._say(conv, "clarify") + " " + self._say(conv, "open_not_ordered")]

    def _confirm_rto(self, conv: dict, n: NLU) -> list[str]:
        if n.yes or n.refuse or n.not_ordered:
            return self._rto(conv, "customer_denied_order")
        if n.no or n.slot or n.date_given:
            self.store.update(conv["id"], stage="slot")
            conv = self.store.get(conv["id"])
            return self._slot(conv, n) if (n.slot or n.date_given) else [self._say(conv, "ask_slot")]
        return [self._say(conv, "clarify") + " " + self._say(conv, "ask_confirm_rto")]

    def _rto(self, conv: dict, reason: str) -> list[str]:
        ok = self._apply(conv, "rto", lambda t, k: t.rto(conv["awb"], reason, idem_key=k), {"reason": reason})
        if not ok:
            return self._wb_fail(conv, {"action": "rto", "reason": reason})
        self.store.update(conv["id"], status="resolved", outcome="rto_confirmed", stage="done", resolved_at=_now())
        self._tl(conv, "resolved", "rto_confirmed")
        return [self._say(conv, "done_rto")]

    # ---- the general stage (open / slot / address / offer)
    def _open_stage(self, conv: dict, n: NLU, text: str) -> list[str]:
        cid, stage = conv["id"], conv["stage"]
        if n.not_ordered:
            if n.refuse:
                return self._rto(conv, "customer_denied_order")
            self.store.update(cid, stage="confirm_rto")
            return [self._say(conv, "ask_confirm_rto")]
        if n.prepaid:
            ok = self._apply(conv, "payment-mode", lambda t, k: t.set_prepaid(conv["awb"], idem_key=k), {"mode": "prepaid"})
            if not ok:
                return self._wb_fail(conv, {"action": "payment-mode"})
            data = conv["data"]
            data["prepaid"] = True
            self.store.update(cid, stage="slot", data=data)
            conv = self.store.get(cid)
            if n.slot or n.date_given:
                return self._slot(conv, n)
            return [self._say(conv, "done_prepaid")]
        has_slot_info = n.slot or n.date_given
        if n.refuse and not has_slot_info:
            if stage == "offer":
                return self._rto(conv, "customer_refused_delivery")
            self.store.update(cid, stage="offer")
            return [self._say(conv, "offer_options")]
        if stage == "offer" and n.choice:
            if n.choice == 1:
                self.store.update(cid, stage="slot")
                return [self._say(conv, "ask_slot")]
            if n.choice == 2:
                return self._open_stage(conv, _flag(n, prepaid=True), text)
            return self._rto(conv, "customer_refused_delivery")
        # address flow: explicit address stage, or a pincode volunteered in any stage
        if stage == "address" or n.pincode or n.bad_pincode:
            return self._address(conv, n)
        if has_slot_info:
            return self._slot(conv, n)
        if n.yes:
            if conv["reason"] == "wrong_address":
                self.store.update(cid, stage="address")
                return [self._say(conv, "ask_address")]
            self.store.update(cid, stage="slot")
            return [self._say(conv, "ask_slot")]
        if n.no:
            if stage == "offer":
                return self._rto(conv, "customer_refused_delivery")
            self.store.update(cid, stage="offer")
            return [self._say(conv, "offer_options")]
        return [self._say(conv, "clarify") + " " + self._reask(conv)]

    def _reask(self, conv: dict) -> str:
        return {
            "address": self._say(conv, "ask_address"),
            "offer": self._say(conv, "offer_options"),
            "slot": self._say(conv, "ask_slot"),
        }.get(conv["stage"], self._say(conv, "ask_slot"))

    # ---- slot (day + time of day)
    def _slot(self, conv: dict, n: NLU) -> list[str]:
        cid = conv["id"]
        data = conv["data"]
        pend = data.setdefault("pending_slot", {})
        valid = valid_reattempt_dates(self.today())
        if n.date_given:
            if n.on_date and n.on_date in valid:
                pend["date"] = n.on_date.isoformat()
            else:
                pend.pop("date", None)
                suggest = valid[0] if valid else self.today() + timedelta(days=1)
                self.store.update(cid, stage="slot", data=data)
                return [self._say(conv, "invalid_date", suggest=self._fmt_date(suggest))]
        if n.slot:
            pend["slot"] = n.slot
        self.store.update(cid, stage="slot", data=data)
        if "date" not in pend and "slot" not in pend:
            return [self._say(conv, "ask_slot")]
        if "date" not in pend:
            return [self._say(conv, "ask_slot_date")]
        if "slot" not in pend:
            return [self._say(conv, "ask_slot_time")]
        d, s = pend["date"], pend["slot"]
        payload = {"date": d, "slot": s, "note": "Confirmed by customer on Dellivery chat"}
        ok = self._apply(conv, "reattempt",
                         lambda t, k: t.reattempt(conv["awb"], d, s, payload["note"], idem_key=k), payload)
        if not ok:
            return self._wb_fail(conv, {"action": "reattempt", **payload})
        data.pop("pending_slot", None)
        parts = (["address_updated"] if data.get("address_done") else []) + (["prepaid"] if data.get("prepaid") else [])
        outcome = "+".join(parts + ["reattempt_scheduled"])
        self.store.update(cid, status="resolved", outcome=outcome, stage="done", data=data,
                          resolved_at=_now(), needs_attention=0)
        self._tl(conv, "resolved", outcome)
        return [self._say(conv, "done_slot", date=self._fmt_date(date.fromisoformat(d)),
                          slot=self._slot_name(conv, s))]

    # ---- address (collect -> pincode check -> write)
    def _address(self, conv: dict, n: NLU) -> list[str]:
        cid = conv["id"]
        data = conv["data"]
        pend = data.setdefault("pending_address", {})
        self.store.update(cid, stage="address")
        if n.bad_pincode and not n.pincode:
            self.store.update(cid, data=data)
            return [self._say(conv, "pincode_invalid")]
        if n.pincode:
            pend["pincode"] = n.pincode
            pend.pop("serviceable", None)
        if n.line1 and (n.pincode or not pend.get("line1")):
            pend["line1"] = n.line1
        if n.landmark:
            pend["landmark"] = n.landmark
        elif pend.get("asked_landmark") and "landmark" not in pend:
            pend["landmark"] = ""  # they were asked and gave none (e.g. "no")
        if n.city:
            pend["city"] = n.city
        pend.setdefault("city", data.get("city") or "")
        # nothing useful yet -> ask for everything once
        if not pend.get("pincode") and not pend.get("line1"):
            self.store.update(cid, data=data)
            return [self._say(conv, "ask_address")]
        if not pend.get("pincode"):
            self.store.update(cid, data=data)
            return [self._say(conv, "ask_pincode")]
        if not pend.get("line1"):
            self.store.update(cid, data=data)
            return [self._say(conv, "ask_line1")]
        if "serviceable" not in pend:
            try:
                info = self._tms(conv).pincode(pend["pincode"])
                pend["serviceable"] = (bool(info.get("valid", True)) and bool(info.get("serviceable", True))
                                       if isinstance(info, dict) else bool(info))
            except TMSError:
                pend["serviceable"] = True  # cannot check right now: do not block the customer, flag it
                self._tl(conv, "pincode_check_unavailable", pend["pincode"])
            self._tl(conv, "pincode_checked", f"{pend['pincode']} serviceable={pend['serviceable']}")
        if not pend["serviceable"]:
            bad = pend.pop("pincode")
            pend.pop("serviceable", None)
            self.store.update(cid, data=data)
            return [self._say(conv, "pincode_unserviceable", pincode=bad)]
        if "landmark" not in pend:
            pend["asked_landmark"] = True
            self.store.update(cid, data=data)
            return [self._say(conv, "ask_landmark")]
        if not pend.get("city"):
            self.store.update(cid, data=data)
            return [self._say(conv, "ask_city")]
        payload = {"line1": pend["line1"], "landmark": pend.get("landmark", ""), "city": pend["city"],
                   "pincode": pend["pincode"]}
        ok = self._apply(conv, "address", lambda t, k: t.update_address(conv["awb"], idem_key=k, **payload), payload)
        if not ok:
            return self._wb_fail(conv, {"action": "address", **payload})
        data.pop("pending_address", None)
        data["address_done"] = True
        self.store.update(cid, stage="slot", data=data)
        return [self._say(conv, "done_address", **{**payload, "landmark": payload["landmark"] or "-"})]

    # ------------------------------------------------------------------ reminders / retries / human
    def remind(self, cid: str) -> list[str]:
        conv = self.store.get(cid)
        if not conv or conv["reminder_sent"] or conv["status"] != "active" or conv["takeover"] or conv["stage"] == "done":
            return []
        text = self._say(conv, "reminder")
        self.store.update(cid, reminder_sent=1)
        self._tl(conv, "reminder_sent", "no reply; one reminder only")
        self._emit(cid, [text])
        return [text]

    def retry_pending(self, cid: str) -> bool:
        """Re-send a write-back that failed earlier. Safe to call repeatedly (ledger + idempotency key)."""
        conv = self.store.get(cid)
        pend = (conv or {}).get("data", {}).get("pending_writeback")
        if not pend:
            return False
        a = pend["action"]
        ok = False
        if a == "reattempt":
            ok = self._apply(conv, a, lambda t, k: t.reattempt(conv["awb"], pend["date"], pend["slot"], pend.get("note", ""), idem_key=k),
                             {"date": pend["date"], "slot": pend["slot"], "note": pend.get("note", "")})
        elif a == "address":
            payload = {k: pend[k] for k in ("line1", "landmark", "city", "pincode")}
            ok = self._apply(conv, a, lambda t, k: t.update_address(conv["awb"], idem_key=k, **payload), payload)
        elif a == "payment-mode":
            ok = self._apply(conv, a, lambda t, k: t.set_prepaid(conv["awb"], idem_key=k), {"mode": "prepaid"})
        elif a == "rto":
            ok = self._apply(conv, a, lambda t, k: t.rto(conv["awb"], pend["reason"], idem_key=k), {"reason": pend["reason"]})
        if ok:
            data = conv["data"]
            data.pop("pending_writeback", None)
            fields = {"data": data, "needs_attention": 0}
            if a == "reattempt":
                fields.update(status="resolved", outcome="reattempt_scheduled", stage="done", resolved_at=_now())
            elif a == "rto":
                fields.update(status="resolved", outcome="rto_confirmed", stage="done", resolved_at=_now())
            self.store.update(cid, **fields)
            self._tl(conv, "writeback_recovered", a)
        return ok

    def human_reply(self, cid: str, text: str) -> None:
        conv = self.store.get(cid)
        self.store.update(cid, takeover=1)
        self._tl(conv, "human_message", "ops agent replied")
        self._emit(cid, [text], role="human")

    def set_takeover(self, cid: str, on: bool) -> None:
        conv = self.store.get(cid)
        self.store.update(cid, takeover=1 if on else 0, needs_attention=0 if not on else conv["needs_attention"])
        self._tl(conv, "takeover_on" if on else "takeover_released", "")


def _now() -> str:
    from .store import now
    return now()


def _flag(n: NLU, **kw) -> NLU:
    for k, v in kw.items():
        setattr(n, k, v)
    return n
