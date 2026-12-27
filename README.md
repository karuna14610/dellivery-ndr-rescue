# Dellivery NDR Rescue

An AI agent that reaches COD customers whose first delivery failed, on a WhatsApp-style chat in their language
(English, Hindi, Hinglish, Tamil), fixes the problem and writes the result back to the TMS.

**Live link:** `<paste your deployed URL>` · **Ops console:** `/console` · **Customer chat:** `/chat/{conversation_id}`

## Run it
```bash
Test logins: none needed. The ops console at /console is open unless OPS_TOKEN is set; if it is, add ?token=<token> to the URL
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then fill TMS_API_KEY (see next step)
python scripts/bootstrap_sandbox.py   # creates a sandbox tenant + sample NDRs, prints the real JSON shapes
export $(grep -v '^#' .env | xargs)   # or use any dotenv loader
uvicorn app.main:app --reload
pytest -q                        # 40 tests, no network needed (in-process fake TMS)
```
Open `http://localhost:8000/console`, click **Pull open NDRs from TMS**, open a row, then use its customer-chat link.

## Deploy (free tier)
Push to GitHub, create a Web Service on Render from the repo (it reads `render.yaml`), set `TMS_API_KEY`
(and optionally `ANTHROPIC_API_KEY`, `OPS_TOKEN`). Keep `ENABLE_EVAL_HOOKS=1`. Check `/health` in an incognito window.

## Test hooks (enabled by `ENABLE_EVAL_HOOKS=1`)
- `POST /api/eval/conversations` `{"awb","tms_api_key"}` → `{"conversation_id","messages":[{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` `{"text"}` → `{"messages":[{"text"}]}` (returns after any TMS write-back)

## Feature status
| Item | Status | Where |
|---|---|---|
| M1 Discovery note | Done | `docs/discovery.md` |
| M2 TMS integration (retry, backoff, rate limit, pagination, idempotent writes) | Done, tested against an in-process fake | `app/tms_client.py`, `tests/test_tms_client.py` |
| M3 Conversation agent (per reason, 4 languages, structured outcome, confirm back, one reminder, polite close) | Done | `app/agent.py`, `app/nlu.py`, `app/i18n.py` |
| M4 Write-back + per-shipment timeline | Done | `app/agent.py`, `timeline` table |
| M5 Ops console (live list, filters, thread, takeover, metrics) | Done | `app/static/console.html` |
| M6 Safety (PII masking, no refund/discount promises, STOP) | Done | `app/pii.py`, `app/i18n.py` |
| G1 Eval harness + ₹ per rescued | Scaffold: adapt `normalise()` to the pack format | `scripts/eval_harness.py` |
| G2 Per-brand config | **Not done** | n/a |
| Bonus: pincode serviceability check, replies in Hindi/Tamil script | Done | `app/agent.py`, `app/i18n.py` |
| Bonus: outbound voice | Not done | n/a |

## Known limitations (be honest in the walkthrough)
- The TMS response shapes (NDR fields, pincode response) were taken from the docs, not from live calls. Run
  `scripts/bootstrap_sandbox.py` and adjust field names in `Agent.start()` if they differ.
- Read-back verification after an ambiguous write is a heuristic (the shipment timeline format is undocumented).
- Rule-based NLU is strong on common phrasing; unusual phrasing needs the optional LLM.
- "Switch to prepaid" only flips the payment mode in the TMS; the payment link is out of scope.
- SQLite on a free host can reset on redeploy; fine for the pilot, not for production.

## AI usage log
- Used Claude (chat) to scaffold the codebase, templates and tests, then reviewed, ran and adjusted it.
- The optional runtime LLM (Claude via API) is used only to classify customer messages (masked), never to write replies.
- **Edit this section to describe what you personally changed and verified before submitting.**

## Pre-submit checklist
Repo public and created after 21 Dec · no secrets in the repo or history (`.env` is ignored) · live link works in
incognito · README + ARCHITECTURE present · endpoints unchanged · tests pass · `docs/discovery.md` updated with
facts from the kick-off transcript.
