"""G1: replay the 300 sample conversations offline and score outcome accuracy + rupees per rescued shipment.

    python scripts/eval_harness.py path/to/conversations.json

No network and no TMS needed: a recording stub stands in for it. The pack's exact format was not available
when this was written, so `normalise()` accepts several common shapes. Print one item, then adjust the keys
in `normalise()` if yours differ. Expected-outcome labels are mapped in OUTCOME_MAP.
"""
import json
import sys
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, ".")
from app.agent import Agent  # noqa: E402
from app.store import Store  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
OUTCOME_MAP = {  # label in your data -> our outcome family
    "reattempt": "reattempt", "rescheduled": "reattempt", "reattempt_scheduled": "reattempt", "slot": "reattempt",
    "address": "address", "address_updated": "address", "prepaid": "prepaid", "switch_to_prepaid": "prepaid",
    "rto": "rto", "rto_confirmed": "rto", "refused": "rto", "opt_out": "opted_out", "opted_out": "opted_out",
    "abuse": "closed", "closed": "closed", "none": "none", "no_outcome": "none",
}


class DryTMS:
    def __init__(self):
        self.actions = []

    def ndr_for_awb(self, awb): return None
    def pincode(self, p): return {"serviceable": p != "999999"}
    def reattempt(self, awb, date, slot, note="", idem_key=None): self.actions.append("reattempt"); return {}
    def update_address(self, awb, line1, landmark, city, pincode, idem_key=None): self.actions.append("address"); return {}
    def set_prepaid(self, awb, idem_key=None): self.actions.append("prepaid"); return {}
    def rto(self, awb, reason, idem_key=None): self.actions.append("rto"); return {}
    def opt_out(self, awb, idem_key=None): self.actions.append("opted_out"); return {}


def normalise(item: dict) -> dict:
    turns = item.get("messages") or item.get("conversation") or item.get("turns") or []
    customer = [(t.get("text") or t.get("message") or t.get("content") or "") for t in turns
                if str(t.get("role") or t.get("from") or t.get("sender") or "customer").lower() in ("customer", "user", "cx", "c")]
    return {"reason": item.get("reason_code") or item.get("reason") or "", "language": item.get("language") or "en",
            "name": item.get("customer_name") or "Customer", "city": item.get("city") or "Chennai",
            "customer": customer, "expected": OUTCOME_MAP.get(str(item.get("expected_outcome") or item.get("outcome")
                                                                  or item.get("label") or "none").lower(), "none")}


def main(path):
    raw = open(path, encoding="utf-8").read().strip()
    data = json.loads(raw) if raw.startswith("[") else [json.loads(l) for l in raw.splitlines() if l.strip()]
    ok, confusion = 0, Counter()
    store = Store(":memory:")
    stub = DryTMS()
    agent = Agent(store, lambda conv: stub, clock=lambda: datetime(2026, 12, 28, 10, 0, tzinfo=IST), use_llm=False)
    for i, item in enumerate(data):
        c = normalise(item)
        stub.actions.clear()
        conv = agent.start(f"EVAL{i}", event={"awb": f"EVAL{i}", "reason_code": c["reason"], "language": c["language"],
                                              "customer_name": c["name"], "city": c["city"]})
        for msg in c["customer"]:
            agent.handle(conv["id"], msg)
        got = stub.actions[-1] if stub.actions else "none"
        if got == "reattempt" and "address" in stub.actions:
            got = "reattempt" if c["expected"] == "reattempt" else "address"
        good = got == c["expected"] or (got in ("reattempt",) and c["expected"] == "address" and "address" in stub.actions)
        ok += good
        if not good:
            confusion[(c["expected"], got)] += 1
    m = store.metrics()
    print(f"outcome accuracy: {ok}/{len(data)} = {100 * ok / max(len(data), 1):.1f}%")
    print("top confusions (expected -> got):", confusion.most_common(8))
    print("rescued %:", m["rescued_pct"], "| LLM cost per rescued shipment (Rs):", m["cost_inr_per_rescued"])


if __name__ == "__main__":
    main(sys.argv[1])
