import copy
import json

import httpx
import pytest

from config.asgi import application
from nightwatch.engine import manager
from scripts.replay_night import FIXTURE


@pytest.fixture
async def client():
    manager.sessions.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://testserver") as client:
        yield client
    manager.sessions.clear()


@pytest.fixture
def event_factory():
    deliveries = json.loads(FIXTURE.read_text())["deliveries"]

    def event(seq, kind, sid="test", **fields):
        templates = {delivery["event"]["type"]: delivery["event"] for delivery in deliveries}
        payload = copy.deepcopy(templates.get(kind, templates["SESSION_END"]))
        ts = f"2026-12-10T23:00:{seq:02}+06:00"
        payload.update(session_id=sid, seq=seq, ts=ts, received_at=ts, type=kind)
        if kind == "SESSION_START":
            payload["config"]["rules"]["rules"] = []
            payload["config"]["gap_timeout_ms"] = 40
        payload.update(fields)
        return payload

    return event
