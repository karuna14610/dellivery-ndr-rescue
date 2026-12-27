import os
os.environ["DELLIVERY_NO_AUTOAPP"] = "1"
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.agent import Agent
from app.store import Store
from app.tms_client import RateLimiter, TMSClient
from tests.mock_tms import MockTMS

IST = ZoneInfo("Asia/Kolkata")
TODAY = date(2026, 12, 28)  # a Monday


class Env:
    def __init__(self):
        self.tms = MockTMS(TODAY)
        self.store = Store(":memory:")
        self.now = datetime(2026, 12, 28, 10, 0, tzinfo=IST)
        self.client = TMSClient("http://tms.test", "key", transport=self.tms.transport(), sleep=lambda s: None,
                                limiter=RateLimiter(10_000, sleep=lambda s: None), max_attempts=4)
        self.agent = Agent(self.store, lambda conv: self.client, clock=lambda: self.now, use_llm=False)

    def start(self, awb="AWB1", reason="customer_unreachable", language="en", **kw):
        self.tms.add(awb, reason, language, **kw)
        return self.agent.start(awb, tms_key="key")

    def say(self, cid, text):
        return self.agent.handle(cid, text)

    def conv(self, cid):
        return self.store.get(cid)


@pytest.fixture
def env():
    return Env()
