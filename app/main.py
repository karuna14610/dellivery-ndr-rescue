"""FastAPI app: eval hooks, customer chat, ops API, ops console, TMS webhook."""
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from .agent import Agent
from .config import settings
from .pii import install_log_masking
from .store import Store
from .tms_client import TMSClient, TMSError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
install_log_masking()
log = logging.getLogger("app")
STATIC = os.path.join(os.path.dirname(__file__), "static")

_clients: dict[str, TMSClient] = {}
_clients_lock = threading.Lock()


def tms_for(conv: dict | None) -> TMSClient:
    """One client per API key. Eval conversations carry the key the tests gave us."""
    key = (conv or {}).get("tms_key") or settings.tms_api_key
    if not key:
        raise TMSError("no TMS API key configured (set TMS_API_KEY or pass tms_api_key)")
    with _clients_lock:
        if key not in _clients:
            _clients[key] = TMSClient(settings.tms_base_url, key, rpm=settings.tms_rpm)
        return _clients[key]


def create_app(store: Store | None = None, tms_factory=None, agent: Agent | None = None,
               start_background: bool = True) -> FastAPI:
    app = FastAPI(title="Dellivery NDR Rescue", version="1.0")
    store = store or Store(settings.db_path)
    agent = agent or Agent(store, tms_factory or tms_for)
    app.state.store, app.state.agent = store, agent

    def ops_auth(request: Request, x_ops_token: str | None = Header(default=None)):
        want = settings.ops_token
        if want and (x_ops_token or request.query_params.get("token")) != want:
            raise HTTPException(401, "ops token required")

    # ------------------------------------------------------------ health
    @app.get("/health")
    def health():
        return {"ok": True, "llm": bool(settings.anthropic_api_key), "eval_hooks": settings.enable_eval_hooks}

    # ------------------------------------------------------------ automated test hooks (env-flagged)
    @app.post("/api/eval/conversations")
    def eval_start(body: dict = Body(...)):
        if not settings.enable_eval_hooks:
            raise HTTPException(404, "eval hooks disabled")
        awb, key = body.get("awb"), body.get("tms_api_key")
        if not awb or not key:
            raise HTTPException(422, "awb and tms_api_key are required")
        try:
            conv = agent.start(awb, tms_key=key, source="eval")
        except TMSError as e:
            raise HTTPException(502, f"TMS unavailable: {e}")
        msgs = [{"text": m["text"]} for m in store.messages(conv["id"]) if m["role"] in ("agent", "human")]
        return {"conversation_id": conv["id"], "messages": msgs}

    @app.post("/api/eval/conversations/{cid}/messages")
    def eval_message(cid: str, body: dict = Body(...)):
        if not settings.enable_eval_hooks:
            raise HTTPException(404, "eval hooks disabled")
        if not store.get(cid):
            raise HTTPException(404, "unknown conversation")
        replies = agent.handle(cid, str(body.get("text", "")))
        return {"messages": [{"text": t} for t in replies]}

    @app.post("/api/eval/conversations/{cid}/remind")
    def eval_remind(cid: str):
        if not settings.enable_eval_hooks:
            raise HTTPException(404, "eval hooks disabled")
        return {"messages": [{"text": t} for t in agent.remind(cid)]}

    # ------------------------------------------------------------ customer web chat (WhatsApp-style)
    @app.get("/chat/{cid}")
    def chat_page(cid: str):
        return FileResponse(os.path.join(STATIC, "chat.html"))

    @app.get("/api/chat/{cid}/messages")
    def chat_poll(cid: str, since: int = 0):
        conv = store.get(cid)
        if not conv:
            raise HTTPException(404, "unknown conversation")
        return {"messages": [m for m in store.messages(cid, since) if m["role"] != "system"],
                "status": conv["status"], "customer": conv.get("customer_name") or ""}

    @app.post("/api/chat/{cid}/messages")
    def chat_send(cid: str, body: dict = Body(...)):
        if not store.get(cid):
            raise HTTPException(404, "unknown conversation")
        agent.handle(cid, str(body.get("text", "")))
        return {"ok": True}

    # ------------------------------------------------------------ TMS webhook (ndr.created)
    @app.post("/api/webhooks/ndr")
    def webhook(payload: dict = Body(...)):
        ev = payload.get("data") or payload.get("ndr") or payload
        awb = ev.get("awb")
        if not awb:
            raise HTTPException(422, "no awb in event")
        conv = agent.start(awb, tms_key=None, event=ev, source="webhook")
        return {"conversation_id": conv["id"]}

    # ------------------------------------------------------------ ops API
    @app.get("/console")
    def console():
        return FileResponse(os.path.join(STATIC, "console.html"))

    @app.get("/", include_in_schema=False)
    def root():
        return FileResponse(os.path.join(STATIC, "console.html"))

    @app.get("/api/ops/metrics", dependencies=[Depends(ops_auth)])
    def metrics():
        return store.metrics()

    @app.get("/api/ops/conversations", dependencies=[Depends(ops_auth)])
    def conversations(status: str | None = None, reason: str | None = None, language: str | None = None,
                      q: str | None = None):
        rows = store.list_conversations(status, reason, language, q)
        return {"items": [{k: r[k] for k in ("id", "awb", "customer_name", "reason", "language", "stage", "status",
                                            "outcome", "takeover", "needs_attention", "created_at", "updated_at",
                                            "resolved_at")} for r in rows]}

    @app.get("/api/ops/conversations/{cid}", dependencies=[Depends(ops_auth)])
    def conversation(cid: str):
        conv = store.get(cid)
        if not conv:
            raise HTTPException(404, "unknown conversation")
        conv.pop("tms_key", None)
        return {"conversation": conv, "messages": store.messages(cid), "timeline": store.timeline_for_awb(conv["awb"])}

    @app.get("/api/ops/shipments/{awb}/timeline", dependencies=[Depends(ops_auth)])
    def shipment_timeline(awb: str):
        return {"awb": awb, "events": store.timeline_for_awb(awb)}

    @app.post("/api/ops/conversations/{cid}/takeover", dependencies=[Depends(ops_auth)])
    def takeover(cid: str):
        agent.set_takeover(cid, True)
        return {"ok": True}

    @app.post("/api/ops/conversations/{cid}/release", dependencies=[Depends(ops_auth)])
    def release(cid: str):
        agent.set_takeover(cid, False)
        return {"ok": True}

    @app.post("/api/ops/conversations/{cid}/reply", dependencies=[Depends(ops_auth)])
    def human_reply(cid: str, body: dict = Body(...)):
        agent.human_reply(cid, str(body.get("text", "")))
        return {"ok": True}

    @app.post("/api/ops/conversations/{cid}/remind", dependencies=[Depends(ops_auth)])
    def remind(cid: str):
        return {"sent": agent.remind(cid)}

    @app.post("/api/ops/conversations/{cid}/retry", dependencies=[Depends(ops_auth)])
    def retry(cid: str):
        return {"recovered": agent.retry_pending(cid)}

    @app.post("/api/ops/register-webhook", dependencies=[Depends(ops_auth)])
    def register_webhook(request: Request):
        url = str(request.base_url).rstrip("/") + "/api/webhooks/ndr"
        try:
            return {"url": url, "tms": tms_for(None).request("POST", "/v1/webhooks", json_body={"url": url})}
        except TMSError as e:
            raise HTTPException(502, f"TMS unavailable: {e}")

    @app.post("/api/ops/ingest", dependencies=[Depends(ops_auth)])
    def ingest(limit: int = Query(25, ge=1, le=500)):
        return _ingest(limit)

    def _ingest(limit: int) -> dict:
        started, skipped = [], 0
        try:
            client = tms_for(None)
            for ev in client.iter_ndr("open"):
                awb = ev.get("awb")
                if not awb:
                    continue
                prev = store.find_active_by_awb(awb)
                if prev and prev["status"] in ("active", "resolved", "opted_out", "closed"):
                    skipped += 1
                    continue
                conv = agent.start(awb, tms_key=None, event=ev, source="ingest")
                started.append(conv["id"])
                if len(started) >= limit:
                    break
        except TMSError as e:
            raise HTTPException(502, f"TMS unavailable: {e}")
        return {"started": len(started), "skipped_existing": skipped, "conversation_ids": started}

    # ------------------------------------------------------------ background worker
    def worker():
        last_ingest = 0.0
        while True:
            try:
                cutoff = (datetime.now(timezone.utc) - timedelta(seconds=settings.reminder_after_s)).isoformat(timespec="seconds")
                for c in store.pending_reminders(cutoff):
                    agent.remind(c["id"])
                for c in store.pending_writebacks():
                    if c["data"].get("pending_writeback"):
                        agent.retry_pending(c["id"])
                if settings.auto_ingest_s and time.time() - last_ingest > settings.auto_ingest_s:
                    last_ingest = time.time()
                    _ingest(50)
            except Exception as e:  # keep the worker alive
                log.warning("worker error: %s", type(e).__name__)
            time.sleep(20)

    if start_background and not os.getenv("PYTEST_CURRENT_TEST"):
        threading.Thread(target=worker, daemon=True, name="worker").start()
    return app


app = create_app() if os.getenv("DELLIVERY_NO_AUTOAPP") != "1" else None
