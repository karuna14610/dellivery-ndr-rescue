# Discovery note: Dellivery NDR Rescue

> Written before building, from the problem statement. **Assumptions marked (A) must be checked against the kick-off call transcript.**

## Users
- **NDR desk agents and shift leads at Dellivery (primary).** Today they phone customers one by one. They want fewer calls, a clear list of what needs a human, and no wrong updates to the TMS.
- **Customers who ordered cash-on-delivery.** Often at work or travelling, many prefer Hindi, Hinglish or Tamil, some did not place the order, some are rude.
- **D2C brands (indirect).** They pay ₹150 to ₹200 for every return to origin (RTO) and want fewer of them without discounts being promised in their name.
- **Dellivery ops head (owner/sponsor).** Cares about RTO rate, cost per rescue and not embarrassing the brands.

## Today's process
About 18% of COD orders fail on the first attempt (unreachable, wrong address, "not ordered", refused). Failures arrive as NDR events in the TMS. Ops calls the customer, writes the outcome back by hand, and a failed first attempt often becomes an RTO. Calls happen in office hours, in one or two languages, with no consistent record (A).

## Success metrics
| Metric | Why | Target (A, to confirm) |
|---|---|---|
| **RTO rate on NDR'd COD orders** (primary) | The money: ₹150-200 each | Relative reduction vs. last 4 weeks |
| **Re-attempt success** (rescheduled shipments delivered) | A booked slot is worthless if the next attempt fails | Higher than manual-call baseline |
| Rescue rate (contacted → slot / address / prepaid) | Direct output of the agent | Track weekly |
| Time to first contact, time to resolve | Speed is the advantage over manual calls | Minutes, not hours |
| **Wrong-write rate** (writes ops had to reverse) | Guardrail: one wrong reschedule costs trust | Near zero; any case is reviewed |
| Opt-out rate, abuse rate, human-takeover rate | Customer experience and agent limits | Watch for spikes |
| ₹ cost per rescued shipment | Must be far below ₹150-200 saved | LLM + infrastructure cost |

## Scope
**In:** the four failure reasons; replies in English, Hindi, Hinglish, Tamil (script and Roman input); reschedule, address correction with pincode check, switch to prepaid, RTO on confirmation; STOP opt-out; one reminder; TMS integration that survives 429/5xx, pagination and lost responses; per-shipment timeline; ops console with filters, human takeover and metrics; PII masking.

**Not in (now):** real WhatsApp Business API (web chat stands in; the channel is one thin layer), outbound voice, payment links or payment collection, refunds or discounts (never offered), per-brand tone/config (G2), address geocoding, non-COD flows.

## Key trade-offs
1. **Templates, not free text.** The LLM (optional) only classifies; every reply is a reviewed template. Cost: less natural. Gain: cannot promise refunds or invent actions.
2. **Write immediately vs confirm.** Reversible, clearly stated requests (slot, address) are written at once and read back to the customer; **RTO is only written after an explicit yes**, because it is the one action that is hard to undo.
3. **Rules first, LLM second.** STOP, abuse, human, refund and all address parsing are rules, so safety does not depend on a model and PII never reaches one.
4. **One live conversation per shipment**, and a write ledger, so duplicates cannot double-reschedule.

## Risks and mitigations
| Risk | Mitigation |
|---|---|
| Wrong reschedule or address | Date rules enforced locally (today..+3 days IST, no Sunday), pincode serviceability check, read-back to customer, ledger, timeline, human takeover |
| TMS flakiness: 429, 500, lost response | Backoff + Retry-After, per-key rate limit, idempotency key per intent, read-back verification, "needs attention" queue with retry |
| Language misread (Hinglish, Tanglish, mixed) | Script + keyword detection, language follows the customer each message, fallback clarification, optional LLM |
| Someone else answers (wrong person) | Not-ordered flow requires explicit confirmation; human takeover |
| Customer asks for money | Fixed no-promise reply; routed to a human on request |
| Privacy | PII masked in LLM prompts and logs; address text never sent to an LLM; STOP honoured at once |
| WhatsApp policy (session window, template approval) (A) | Channel layer is thin; first message would be an approved template in production |
| Prepaid switch without a payment link may confuse | Wording does not promise a link; flagged as an open question for the client |

## Open questions for the client
Who sends the payment link after "switch to prepaid"? What are the per-brand rules on reschedule limits? What is today's measured rescue rate?
