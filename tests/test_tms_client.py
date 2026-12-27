import httpx
import pytest

from app.tms_client import RateLimiter, TMSClient, TMSError
from tests.conftest import TODAY
from tests.mock_tms import MockTMS


def client_for(tms, **kw):
    return TMSClient("http://tms.test", "k", transport=tms.transport(), sleep=lambda s: None,
                     limiter=RateLimiter(10_000, sleep=lambda s: None), **kw)


def test_pagination_walks_every_page():
    tms = MockTMS(TODAY)
    for i in range(120):
        tms.add(f"A{i}", "unreachable")
    got = list(client_for(tms).iter_ndr("open", per_page=50))
    assert len(got) == 120 and len({e["awb"] for e in got}) == 120


def test_retries_5xx_and_429_on_reads():
    tms = MockTMS(TODAY)
    tms.add("A1", "unreachable")
    tms.fail_reads = 2
    tms.rate_limit_once = True
    c = client_for(tms)
    assert c.ndr_for_awb("A1")["awb"] == "A1"
    assert tms.calls >= 3


def test_gives_up_after_max_attempts_on_reads():
    tms = MockTMS(TODAY)
    tms.fail_reads = 99
    with pytest.raises(TMSError):
        client_for(tms, max_attempts=3).shipment("A1")


def test_lost_response_write_is_applied_exactly_once():
    tms = MockTMS(TODAY)
    tms.add("A1", "unreachable")
    tms.lose_response_once = 2  # applied, but the first two answers are lost
    client_for(tms).reattempt("A1", "2026-12-29", "morning", "n", idem_key="k1")
    assert len(tms.applied("reattempt")) == 1


def test_write_failing_before_apply_is_retried_then_applied_once():
    tms = MockTMS(TODAY)
    tms.add("A1", "unreachable")
    tms.fail_writes = 2
    client_for(tms).reattempt("A1", "2026-12-29", "morning", "n", idem_key="k1")
    assert len(tms.applied("reattempt")) == 1


def test_every_response_lost_still_applies_exactly_once():
    tms = MockTMS(TODAY)
    tms.add("A1", "unreachable")
    tms.lose_response_once = 99  # applied once, every response lost, idempotency replay also answers 200 though
    # first call applies; replays return the stored 200, so the client succeeds on attempt 2
    client_for(tms).reattempt("A1", "2026-12-29", "morning", "n", idem_key="k9")
    assert len(tms.applied("reattempt")) == 1


def test_client_error_is_not_retried():
    tms = MockTMS(TODAY)
    tms.add("A1", "unreachable")
    before = tms.calls
    with pytest.raises(TMSError) as e:
        client_for(tms).reattempt("A1", "2026-12-27", "morning", "n")  # Sunday
    assert e.value.status == 422 and tms.calls - before == 1


def test_rate_limiter_blocks_beyond_rpm():
    t = {"now": 0.0}
    slept = []

    def sleep(s):
        slept.append(s)
        t["now"] += s

    rl = RateLimiter(3, clock=lambda: t["now"], sleep=sleep)
    for _ in range(3):
        rl.acquire()
    assert slept == []
    rl.acquire()  # the 4th inside the same minute must wait
    assert slept and sum(slept) >= 59


def test_readback_optout_uses_the_flag_not_a_substring():
    tms = MockTMS(TODAY)
    tms.add("A1", "unreachable")
    c = client_for(tms)
    assert c.confirm_applied("A1", "opt-out", {}) is False  # "opted_out": false must not look like success
    c.opt_out("A1")
    assert c.confirm_applied("A1", "opt-out", {}) is True


def test_readback_detects_an_applied_write():
    tms = MockTMS(TODAY)
    tms.add("A1", "unreachable")
    c = client_for(tms)
    payload = {"date": "2026-12-29", "slot": "morning", "note": "n"}
    assert c.confirm_applied("A1", "reattempt", payload) is False
    c.reattempt("A1", "2026-12-29", "morning", "n")
    assert c.confirm_applied("A1", "reattempt", payload) is True
