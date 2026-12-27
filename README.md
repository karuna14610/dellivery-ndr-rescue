# Dellivery NDR Rescue

An AI agent that reaches COD customers whose first delivery failed, on a WhatsApp-style chat in their language
(English, Hindi, Hinglish, Tamil), fixes the problem and writes the result back to the TMS.

**Live link:** `<https://dellivery-ndr-rescue-f191.onrender.com>` · **Ops console:** `/console` · **Customer chat:** `/chat/{conversation_id}`

**Test logins:** none needed. The ops console at `/console` is open unless `OPS_TOKEN` is set; if it is, add `?token=<token>` to the URL.

## Run it
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then fill TMS_API_KEY (see next step)
python scripts/bootstrap_sandbox.py   # creates a sandbox tenant + sample NDRs, prints the real JSON shapes
export $(grep -v '^#' .env | xargs)   # or use any dotenv loader
uvicorn app.main:app --reload
pytest -q                        # 44 tests, no network needed (in-process fake TMS)
```
Open `http://localhost:8000/console`, click **Pull open NDRs from TMS**, open a row, then use its customer-chat link.

## Deploy (free tier)
Push to GitHub, create a Web Service on Render from the repo (Docker runtime), and set `TMS_BASE_URL`, `TMS_API_KEY`
and `ENABLE_EVAL_HOOKS=1` (optionally `ANTHROPIC_API_KEY`, `OPS_TOKEN`). Check `/health` in an incognito window.
Never commit keys: `.env` is git-ignored and `.env.example` has no secrets.

## Test hooks (enabled by `ENABLE_EVAL_HOOKS=1`)
- `POST /api/eval/conversations` `{"awb","tms_api_key"}` → `{"conversation_id","messages":[{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` `{"text"}` → `{"messages":[{"text"}]}` (returns after any TMS write-back)

## Other endpoints
- `GET /health`, `GET /console` (ops console), `GET /chat/{id}` (customer web chat)
- `POST /api/webhooks/ndr` receives TMS `ndr.created` events; `POST /api/ops/register-webhook` registers it with the TMS
- `POST /api/ops/ingest` pulls open NDRs (paginated); `GET /api/ops/conversations`, `/api/ops/metrics`,
  `/api/ops/shipments/{awb}/timeline`; takeover, release, reply, remind and retry actions per conversation

## Feature status
| Item | Status | Where |
|---|---|---|
| M1 Discovery note | Done | `docs/discovery.md` |
| M2 TMS integration (retry, backoff, rate limit, pagination, idempotent writes) | Done; unit-tested against an in-process fake that mimics the sandbox failure modes | `app/tms_client.py`, `tests/test_tms_client.py` |
| M3 Conversation agent (per reason, 4 languages, structured outcome, confirm back, one reminder, polite close) | Done | `app/agent.py`, `app/nlu.py`, `app/i18n.py` |
| M4 Write-back + per-shipment timeline | Done | `app/agent.py`, `timeline` table |
| M5 Ops console (live list, filters, thread, takeover, metrics) | Done | `app/static/console.html` |
| M6 Safety (PII masking, no refund/discount promises, STOP) | Done | `app/pii.py`, `app/i18n.py` |
| G1 Eval harness + ₹ per rescued | Scaffold only: `normalise()` must be adapted to the sample-conversation format | `scripts/eval_harness.py` |
| G2 Per-brand config | **Not done** | n/a |
| Bonus: pincode serviceability check, replies in Hindi/Tamil script | Done | `app/agent.py`, `app/i18n.py` |
| Bonus: outbound voice | Not done | n/a |

## Known limitations
- NDR list, shipment and pincode response shapes were checked against live sandbox responses. Reason codes other than
  `CUSTOMER_NOT_REACHABLE` are mapped by keyword (`app/agent.py`, `REASON_MAP`) and were not all verified; unknown codes
  fall back to a generic "pick a day and time" flow.
- Read-back verification after an ambiguous write uses the documented shipment fields, but it has only been tested
  against my fake TMS, not against a real lost response.
- Rule-based understanding is strong on common phrasing; unusual phrasing needs the optional LLM.
- "Switch to prepaid" only changes the payment mode in the TMS; sending a payment link is out of scope.
- SQLite on a free host can reset on redeploy; fine for a pilot, not for production.
- Not tested with the real sample conversations (G1) because I did not adapt the harness to their format.

## AI usage log
- I used Claude (chat) to generate the first version of the codebase, reply templates and tests.
- I then created a sandbox tenant and checked the real TMS responses, fixed the code to match them, deployed
  the app to Render, and tested the ops console, the customer chat and the two /api/eval endpoints on the live URL.
- I read through the agent and TMS client code to understand the flow: ledger check, idempotency key, retries,
  read-back, and the state machine for each failure reason.
- The optional runtime LLM (Claude via API) is not enabled on the live deployment; the agent uses rules only.
  When enabled, it only classifies customer messages after PII masking and never writes replies.

## Pre-submit checklist
Repo public and created after 21 Dec · no secrets in the repo or history (`.env` is ignored) · live link works in
incognito · README + ARCHITECTURE present · endpoints unchanged · tests pass · `docs/discovery.md` updated with
facts from the kick-off transcript.
