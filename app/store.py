"""SQLite persistence: conversations, messages, per-shipment timeline, and a write-back ledger."""
import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(
  id TEXT PRIMARY KEY, awb TEXT NOT NULL, tms_key TEXT, customer_name TEXT, reason TEXT, language TEXT,
  stage TEXT, status TEXT, outcome TEXT, data TEXT DEFAULT '{}', takeover INTEGER DEFAULT 0,
  needs_attention INTEGER DEFAULT 0, reminder_sent INTEGER DEFAULT 0, source TEXT,
  created_at TEXT, updated_at TEXT, last_customer_at TEXT, last_agent_at TEXT, resolved_at TEXT,
  llm_calls INTEGER DEFAULT 0, cost_inr REAL DEFAULT 0, contacted INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_conv_awb ON conversations(awb);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id TEXT, role TEXT, text TEXT, ts TEXT);
CREATE INDEX IF NOT EXISTS ix_msg_conv ON messages(conv_id, id);
CREATE TABLE IF NOT EXISTS timeline(
  id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id TEXT, awb TEXT, kind TEXT, detail TEXT, ts TEXT);
CREATE INDEX IF NOT EXISTS ix_tl_awb ON timeline(awb, id);
CREATE TABLE IF NOT EXISTS writebacks(
  id INTEGER PRIMARY KEY AUTOINCREMENT, conv_id TEXT, awb TEXT, action TEXT, payload_hash TEXT,
  payload TEXT, status TEXT, error TEXT, ts TEXT);
CREATE INDEX IF NOT EXISTS ix_wb ON writebacks(awb, action, id);
"""

RESCUED = ("reattempt_scheduled", "address_updated", "address_updated+reattempt_scheduled",
           "prepaid", "prepaid+reattempt_scheduled", "address_updated+prepaid+reattempt_scheduled")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL") if path != ":memory:" else None
            self.db.executescript(SCHEMA)

    def _q(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    # ---- conversations ----
    def create_conversation(self, awb, customer_name, reason, language, tms_key=None, source="ingest") -> str:
        cid = uuid.uuid4().hex[:12]
        t = now()
        self._q("""INSERT INTO conversations(id,awb,tms_key,customer_name,reason,language,stage,status,data,source,
                   created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (cid, awb, tms_key, customer_name, reason, language, "open", "active", "{}", source, t, t))
        return cid

    def get(self, cid: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
        return self._conv(r)

    @staticmethod
    def _conv(r) -> dict | None:
        if not r:
            return None
        d = dict(r)
        d["data"] = json.loads(d.get("data") or "{}")
        return d

    def update(self, cid: str, **fields) -> None:
        if "data" in fields and not isinstance(fields["data"], str):
            fields["data"] = json.dumps(fields["data"], ensure_ascii=False)
        fields["updated_at"] = now()
        cols = ", ".join(f"{k}=?" for k in fields)
        self._q(f"UPDATE conversations SET {cols} WHERE id=?", (*fields.values(), cid))

    def add_cost(self, cid: str, cost_inr: float) -> None:
        self._q("UPDATE conversations SET llm_calls=llm_calls+1, cost_inr=cost_inr+? WHERE id=?", (cost_inr, cid))

    def find_active_by_awb(self, awb: str) -> dict | None:
        with self.lock:
            r = self.db.execute(
                "SELECT * FROM conversations WHERE awb=? ORDER BY created_at DESC LIMIT 1", (awb,)).fetchone()
        return self._conv(r)

    def list_conversations(self, status=None, reason=None, language=None, q=None, limit=200) -> list[dict]:
        sql, args = "SELECT * FROM conversations WHERE 1=1", []
        if status == "needs_attention":
            sql += " AND needs_attention=1"
        elif status == "takeover":
            sql += " AND takeover=1"
        elif status:
            sql += " AND status=?"
            args.append(status)
        if reason:
            sql += " AND reason=?"
            args.append(reason)
        if language:
            sql += " AND language=?"
            args.append(language)
        if q:
            sql += " AND (awb LIKE ? OR customer_name LIKE ?)"
            args += [f"%{q}%", f"%{q}%"]
        sql += " ORDER BY updated_at DESC LIMIT ?"
        args.append(limit)
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        return [self._conv(r) for r in rows]

    def pending_reminders(self, older_than_iso: str) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                """SELECT * FROM conversations WHERE status='active' AND takeover=0 AND reminder_sent=0
                   AND contacted=1 AND stage NOT IN ('done') AND last_agent_at IS NOT NULL AND last_agent_at < ?
                   AND (last_customer_at IS NULL OR last_customer_at < last_agent_at)""",
                (older_than_iso,)).fetchall()
        return [self._conv(r) for r in rows]

    def pending_writebacks(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM conversations WHERE needs_attention=1 AND status IN ('active','needs_attention')").fetchall()
        return [self._conv(r) for r in rows]

    # ---- messages / timeline ----
    def add_message(self, cid: str, role: str, text: str) -> int:
        cur = self._q("INSERT INTO messages(conv_id,role,text,ts) VALUES(?,?,?,?)", (cid, role, text, now()))
        return cur.lastrowid

    def messages(self, cid: str, since_id: int = 0) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT id,role,text,ts FROM messages WHERE conv_id=? AND id>? ORDER BY id", (cid, since_id)).fetchall()
        return [dict(r) for r in rows]

    def add_timeline(self, cid: str, awb: str, kind: str, detail: str = "") -> None:
        self._q("INSERT INTO timeline(conv_id,awb,kind,detail,ts) VALUES(?,?,?,?,?)", (cid, awb, kind, detail, now()))

    def timeline_for_awb(self, awb: str) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT id,conv_id,kind,detail,ts FROM timeline WHERE awb=? ORDER BY id", (awb,)).fetchall()
        return [dict(r) for r in rows]

    # ---- write-back ledger (no double reschedules) ----
    def last_done_writeback(self, awb: str, action: str) -> dict | None:
        with self.lock:
            r = self.db.execute(
                "SELECT * FROM writebacks WHERE awb=? AND action=? AND status='done' ORDER BY id DESC LIMIT 1",
                (awb, action)).fetchone()
        return dict(r) if r else None

    def count_done_writebacks(self, awb: str, action: str) -> int:
        with self.lock:
            return self.db.execute(
                "SELECT COUNT(*) FROM writebacks WHERE awb=? AND action=? AND status='done'", (awb, action)).fetchone()[0]

    def record_writeback(self, cid, awb, action, payload_hash, payload, status, error="") -> None:
        self._q("""INSERT INTO writebacks(conv_id,awb,action,payload_hash,payload,status,error,ts)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (cid, awb, action, payload_hash, json.dumps(payload, ensure_ascii=False), status, error, now()))

    # ---- metrics ----
    def metrics(self) -> dict:
        with self.lock:
            rows = [dict(r) for r in self.db.execute("SELECT * FROM conversations").fetchall()]
        total = len(rows)
        contacted = [r for r in rows if r["contacted"]]
        resolved = [r for r in rows if r["status"] == "resolved"]
        rescued = [r for r in resolved if r["outcome"] in RESCUED]
        rto = [r for r in resolved if r["outcome"] == "rto_confirmed"]
        secs = []
        for r in resolved:
            if r["resolved_at"] and r["created_at"]:
                a = datetime.fromisoformat(r["created_at"])
                b = datetime.fromisoformat(r["resolved_at"])
                secs.append((b - a).total_seconds())
        cost = sum(r["cost_inr"] or 0 for r in rows)
        c = len(contacted)
        return {
            "conversations": total,
            "contacted": c,
            "resolved": len(resolved),
            "rescued": len(rescued),
            "rto_confirmed": len(rto),
            "opted_out": sum(1 for r in rows if r["status"] == "opted_out"),
            "closed": sum(1 for r in rows if r["status"] == "closed"),
            "handover": sum(1 for r in rows if r["takeover"]),
            "needs_attention": sum(1 for r in rows if r["needs_attention"]),
            "rescued_pct": round(100 * len(rescued) / c, 1) if c else 0.0,
            "resolved_pct": round(100 * len(resolved) / c, 1) if c else 0.0,
            "avg_time_to_resolve_s": round(sum(secs) / len(secs), 1) if secs else None,
            "llm_cost_inr_total": round(cost, 4),
            "cost_inr_per_rescued": round(cost / len(rescued), 4) if rescued else None,
        }
