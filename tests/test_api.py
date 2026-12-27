import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import Env


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "1")
    env = Env()
    app = create_app(store=env.store, agent=env.agent, start_background=False)
    return TestClient(app), env


def test_eval_hooks_contract(client):
    c, env = client
    env.tms.add("AWB9", "customer_unreachable", "hinglish")
    r = c.post("/api/eval/conversations", json={"awb": "AWB9", "tms_api_key": "key"})
    assert r.status_code == 200
    body = r.json()
    assert body["conversation_id"] and body["messages"] and "text" in body["messages"][0]
    r2 = c.post(f"/api/eval/conversations/{body['conversation_id']}/messages", json={"text": "kal shaam"})
    assert r2.status_code == 200 and r2.json()["messages"][0]["text"]
    assert env.tms.applied("reattempt")  # write-back finished before the reply came back


def test_eval_hooks_are_off_without_the_flag(monkeypatch):
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "0")
    env = Env()
    c = TestClient(create_app(store=env.store, agent=env.agent, start_background=False))
    assert c.post("/api/eval/conversations", json={"awb": "x", "tms_api_key": "k"}).status_code == 404


def test_ops_api_and_takeover(client):
    c, env = client
    env.tms.add("AWB1", "address_incomplete", "en")
    env.tms.add("AWB2", "customer_unreachable", "ta")
    ids = [c.post("/api/eval/conversations", json={"awb": a, "tms_api_key": "key"}).json()["conversation_id"]
           for a in ("AWB1", "AWB2")]
    assert len(c.get("/api/ops/conversations").json()["items"]) == 2
    assert len(c.get("/api/ops/conversations?reason=wrong_address").json()["items"]) == 1
    assert c.get("/api/ops/conversations?language=ta").json()["items"][0]["awb"] == "AWB2"
    c.post(f"/api/ops/conversations/{ids[0]}/reply", json={"text": "Hi, this is Priya from support"})
    detail = c.get(f"/api/ops/conversations/{ids[0]}").json()
    assert detail["conversation"]["takeover"] == 1 and "tms_key" not in detail["conversation"]
    assert any(m["role"] == "human" for m in detail["messages"])
    assert c.get("/api/ops/metrics").json()["contacted"] == 2
    assert c.get("/api/ops/shipments/AWB1/timeline").json()["events"]


def test_web_chat_roundtrip(client):
    c, env = client
    env.tms.add("AWB1", "customer_unreachable", "en")
    cid = c.post("/api/eval/conversations", json={"awb": "AWB1", "tms_api_key": "key"}).json()["conversation_id"]
    c.post(f"/api/chat/{cid}/messages", json={"text": "tomorrow evening"})
    msgs = c.get(f"/api/chat/{cid}/messages").json()["messages"]
    assert [m["role"] for m in msgs][:2] == ["agent", "customer"] and msgs[-1]["role"] == "agent"
    assert c.get(f"/chat/{cid}").status_code == 200 and c.get("/console").status_code == 200


def test_ops_token_is_enforced_when_configured(monkeypatch):
    monkeypatch.setenv("OPS_TOKEN", "s3cret")
    env = Env()
    c = TestClient(create_app(store=env.store, agent=env.agent, start_background=False))
    assert c.get("/api/ops/metrics").status_code == 401
    assert c.get("/api/ops/metrics", headers={"X-Ops-Token": "s3cret"}).status_code == 200
