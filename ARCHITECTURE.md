# Architecture

```
            ┌─────────────┐  webhook ndr.created / poll GET /v1/ndr (paginated)
   TMS  ───▶│  Ingestion  │──────────────┐
 (sandbox)  └─────────────┘              ▼
     ▲                          ┌──────────────────┐   classify (masked text only)   ┌──────────┐
     │ idempotent writes        │  Agent (state    │◀───────────────────────────────▶│ NLU      │
     │ + read-back              │  machine / flow) │      rules first, optional LLM  └──────────┘
┌────┴─────────┐                └───────┬──────────┘
│ TMS client   │◀───── _apply(): ledger check → idempotency key → retry → verify
│ retry/limit/ │                        │ templates (en/hi/hinglish/ta)
│ pagination   │                        ▼
└──────────────┘            ┌──────────────────────┐         ┌───────────────────────┐
                            │ Customer channel     │◀───────▶│ Ops console           │
                            │ WhatsApp-style web   │  SQLite │ list, filters, thread,│
                            │ chat  /chat/{id}     │         │ takeover, metrics     │
                            └──────────────────────┘         └───────────────────────┘
        Test hooks: POST /api/eval/conversations, POST /api/eval/conversations/{id}/messages
```

## Flow per failure reason
`unreachable → slot` · `wrong_address → address → slot` · `not_ordered → confirm_ordered → confirm_rto` · `refused → offer (1 re-attempt / 2 prepaid / 3 return)`. Any stage can end in STOP (opt-out), abuse (polite close), "agent" (takeover) or a refund request (fixed no-promise reply).

## Data model (SQLite)
| Table | Purpose |
|---|---|
| `conversations` | one per shipment: awb, reason, language, stage, status, outcome, `data` JSON (pending slot/address, pending write-back), takeover, needs_attention, reminder_sent, cost |
| `messages` | customer / agent / human messages, ordered |
| `timeline` | every event per shipment (NDR received, messages, TMS writes, failures, takeover, resolution) |
| `writebacks` | ledger of every TMS write: action, payload hash, status |

## Making writes safe
1. **Ledger check:** if the latest *successful* write for (awb, action) has the same payload hash, nothing is sent. A real change (different payload) is sent; going back to an older value works because only the latest write is compared.
2. **Idempotency key** = `conversation:action:sequence:payload-hash`. Stable across retries of one attempt (so a lost response is replayed by the TMS, not re-applied), different for a genuine new change.
3. **Retry** 429 (honour `Retry-After`, all threads back off) and 5xx/timeouts with jittered exponential backoff; client errors (4xx) are not retried.
4. **Read-back**: if a write fails ambiguously after retries, `GET /v1/shipments/{awb}` is checked heuristically (the timeline format is undocumented).
5. **Still failing:** the customer gets an honest "noted, team will confirm" message, the conversation is flagged *needs attention*, and the worker retries; ops can retry from the console.

## Trade-offs
- SQLite + one process: simple and enough for the pilot; Postgres and a queue are the next step for scale.
- Sync TMS client in a thread pool: easy to reason about; the 30 req/min limit, not CPU, is the bottleneck.
- Heuristic read-back: documented limitation; the idempotency key does the heavy lifting.
- Rules cover English/Hindi/Hinglish/Tamil keywords; the optional LLM raises recall on unusual phrasing but is never trusted for safety labels.
