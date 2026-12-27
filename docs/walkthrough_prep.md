# Walkthrough prep (20 minutes, AI-led). Know these cold.

## 1. Role-play: explain a wrong reschedule to the Dellivery ops head
Say, in order: (1) what happened in plain words ("customer asked for Tuesday morning, we booked Wednesday"),
(2) the cause (be specific: e.g. date parsed from "kal" when it was said on Sunday night; or lost TMS response),
(3) impact (one failed attempt = risk of an RTO, ₹150-200), (4) what you did now (fixed the shipment, told the
customer), (5) what stops it recurring (read-back to the customer, date rules enforced locally, ledger +
idempotency, timeline to trace it, wrong-write rate as a tracked guardrail). Do not blame the customer or the model.

## 2. Scoping trade-offs (have one sentence each)
- Templates instead of generated replies → can never promise a refund; cost: less natural.
- Write immediately for slot/address (reversible), confirm for RTO (irreversible).
- Rules for safety labels, LLM optional for recall; address text never goes to an LLM.
- Web chat instead of real WhatsApp: the channel is one thin layer; production needs approved templates.
- Skipped: G2 brand config, voice, payment links. Why: 5 days, and they do not change the core rescue loop.

## 3. What to measure in week 1 of a real rollout
Baseline first (manual-call rescue rate, RTO rate). Then: time to first contact, rescue rate by reason and
language, re-attempt success (delivered?), wrong-write rate (ops reversals), opt-out and abuse rate, human
takeover rate, ₹ cost per rescued shipment, TMS error/429 rate. Review 20 conversations by hand every day.

## Questions they may ask about the code
- Walk through `_apply()` in `app/agent.py` (ledger → key → retry → read-back).
- Why is the idempotency key `conversation:action:sequence:hash` and not just the hash?
- What happens if the TMS answers 500 after applying a write? What if it never answers?
- Show where STOP is handled and why it runs before any stage logic.
- Where is PII masked and what is never sent to the LLM?
