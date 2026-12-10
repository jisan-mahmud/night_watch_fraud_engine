import asyncio
import copy
import random

import pytest

from scripts.replay_night import replay


async def post(client, payload):
    response = await client.post("/decide", json=payload)
    return response.status_code, response.json()


async def test_night_zero(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
    checks, failures = await replay(client)
    assert checks == 41
    assert not failures


async def test_ordering_delivery_identity_and_isolation(client, event_factory):
    event = event_factory
    for sid in ("test", "other"):
        assert (await post(client, event(1, "SESSION_START", sid)))[0] == 200
    payload = event(3, "TRANSFER")
    first = asyncio.create_task(post(client, payload))
    await asyncio.sleep(.005)
    duplicate = asyncio.create_task(post(client, dict(reversed(list(payload.items())))))
    assert await post(client, {**payload, "ignored": True}) == (409, {"error": "PAYLOAD_MISMATCH"})
    assert not first.done()
    assert (await post(client, event(2, "TRANSFER", "other")))[1]["balance_after"] == 65000
    assert (await post(client, event(2, "TRANSFER", amount=0)))[0] == 400
    assert (await post(client, event(2, "TRANSFER")))[1]["balance_after"] == 65000
    initial, repeated = await asyncio.gather(first, duplicate)
    assert initial == repeated
    assert initial[1]["balance_after"] == 50000
    assert await post(client, payload) == initial


async def test_gap_and_client_cancellation(client, event_factory):
    event = event_factory
    await post(client, event(1, "SESSION_START"))
    request = asyncio.create_task(post(client, event(4, "TRANSFER")))
    await asyncio.sleep(.01)
    request.cancel()
    with pytest.raises(asyncio.CancelledError):
        await request
    assert (await post(client, event(4, "TRANSFER")))[1]["balance_after"] == 65000
    assert await post(client, event(3, "LOGIN")) == (409, {"error": "STALE_SEQ"})
    assert (await post(client, event(5, "TRANSFER")))[1]["balance_after"] == 50000


async def test_concurrent_withdrawals(client, event_factory):
    event = event_factory
    await post(client, event(1, "SESSION_START"))
    seqs = list(range(2, 32))
    random.Random(173).shuffle(seqs)
    results = dict(zip(seqs, await asyncio.gather(*(post(client, event(seq, "TRANSFER")) for seq in seqs))))
    for seq in range(2, 32):
        status, body = results[seq]
        assert status == 200
        assert body["balance_after"] == 80000 - min(seq - 1, 5) * 15000
        assert body["decision"] == ("APPROVE" if seq <= 6 else "DECLINE")


async def test_failed_compilation_consumes_turn(client, event_factory):
    event = event_factory
    start = event(1, "SESSION_START")
    rules = start["config"]["rules"]
    rules["default"] = {"decision": "DECLINE", "reason": "CARD_TESTING"}
    rules["rules"] = [{"id": "x", "priority": 1, "enabled": True, "text": "Unreadable."}]
    assert await post(client, start) == (422, {"error": "COMPILATION_FAILED"})
    assert await post(client, start) == (422, {"error": "COMPILATION_FAILED"})
    assert (await post(client, event(2, "TRANSFER")))[1]["reason_codes"] == ["CARD_TESTING"]
    update = event(3, "RULES_UPDATE", rules={**rules, "default": {"decision": "APPROVE", "reason": "NONE"}})
    assert await post(client, update) == (422, {"error": "COMPILATION_FAILED"})
    assert (await post(client, event(4, "TRANSFER")))[1]["decision"] == "DECLINE"


async def test_holds_and_verdicts(client, event_factory):
    event = event_factory
    start = event(1, "SESSION_START")
    config = start["config"]
    config["rules"]["default"]["decision"] = "HOLD"
    config["accounts"].append({"account_id": "A-to", "customer_id": "C-to", "balance": 5})
    config["hold_capacity_per_hour"] = 2
    await post(client, start)

    def transfer(seq):
        payload = event(seq, "TRANSFER", rail="INTERNAL")
        payload["counterparty"]["account_id"] = "A-to"
        return payload

    assert (await post(client, transfer(2)))[1]["decision"] == "HOLD"
    await post(client, event(3, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD"))
    await post(client, event(4, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD"))
    assert (await post(client, transfer(5)))[1]["balance_after"] == 65000
    await post(client, event(6, "ANALYST_VERDICT", ref_seq=5, verdict="LEGIT"))
    assert (await post(client, transfer(7)))[1]["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    customer = copy.deepcopy(transfer(2)["customer"])
    customer["id"] = "C-to"
    status, body = await post(client, event(8, "SALARY_CREDIT", customer=customer,
                                           account_id="A-to", amount=1, source="employer"))
    assert status == 200 and body["balance_after"] == 30006
    midnight = transfer(9)
    midnight.update(ts="2026-12-11T00:00:00+06:00", received_at="2026-12-11T00:00:00+06:00")
    assert (await post(client, midnight))[1]["decision"] == "HOLD"


@pytest.mark.parametrize(("mutator", "expected"), [
    (lambda e: e.pop("amount"), "MISSING_FIELD"),
    (lambda e: e.update(amount=True), "INVALID_FIELD"),
    (lambda e: e.update(rail="ACH"), "INVALID_FIELD"),
    (lambda e: e.update(type="PAYMENT"), "UNKNOWN_TYPE"),
    (lambda e: e.update(session_id="missing"), "UNKNOWN_SESSION"),
    (lambda e: e.update(account_id="missing"), "UNKNOWN_ACCOUNT"),
    (lambda e: e.update(ts="2026-12-10T23:00:01Z"), "INVALID_FIELD"),
    (lambda e: e["counterparty"].pop("first_seen"), "MISSING_FIELD"),
])
async def test_validation_and_replacement(client, event_factory, mutator, expected):
    event = event_factory
    await post(client, event(1, "SESSION_START"))
    bad = event(2, "TRANSFER")
    mutator(bad)
    assert await post(client, bad) == (400, {"error": expected})
    assert (await post(client, event(2, "TRANSFER")))[0] == 200


async def test_remaining_events_freeze_and_incoming_credit(client, event_factory):
    event = event_factory
    start = event(1, "SESSION_START")
    start["config"]["rules"]["rules"] = [{
        "id": "freeze", "enabled": True, "priority": 0,
        "text": "If the amount equals 200, decline it as card testing and freeze the account. Don't check any further rules.",
    }]
    assert (await post(client, start))[0] == 200
    customer = event(2, "TRANSFER")["customer"]
    account = {"customer": customer, "account_id": "A-113", "amount": 200}
    other_events = [
        ("DEVICE_CHANGE", {"customer": customer, "old_device_id": "old", "new_device_id": "new"}),
        ("PASSWORD_RESET", {"customer": customer, "device_id": "new", "method": "SMS_OTP"}),
        ("BENEFICIARY_ADD", {"customer": customer, "beneficiary": {"account_id": "X", "bank": "", "name": ""}}),
    ]
    for seq, (kind, fields) in enumerate(other_events, 2):
        assert (await post(client, event(seq, kind, **fields)))[1]["decision"] == "ACK"
    status, body = await post(client, event(5, "CARD_TXN", **account, card_id="card", entry_mode="ONLINE",
                                           merchant={"id": "merchant", "category": "GROCERY", "country": "BD"}))
    assert status == 200 and body["actions"] == [{"type": "FREEZE", "account_id": "A-113"}]
    for seq, kind, fields in [
        (6, "MFS_CASHOUT", {"agent_id": "agent", "geo": "Dhaka", "memo": None}),
        (7, "BILL_PAY", {"biller_category": "ELECTRICITY"}),
    ]:
        status, body = await post(client, event(seq, kind, **account, **fields))
        assert status == 200 and body["reason_codes"] == ["ACCOUNT_FROZEN"]
        assert "facts" not in body
    status, body = await post(client, event(8, "REMITTANCE_IN", **account, source_country="MY"))
    assert status == 200 and body["balance_after"] == 80200


async def test_confirmed_fraud_includes_declined_transfer(client, event_factory):
    event = event_factory
    start = event(1, "SESSION_START")
    start["config"]["rules"]["default"]["decision"] = "DECLINE"
    await post(client, start)
    assert (await post(client, event(2, "TRANSFER")))[1]["decision"] == "DECLINE"
    await post(client, event(3, "ANALYST_VERDICT", ref_seq=2, verdict="FRAUD"))
    update = event(4, "RULES_UPDATE")
    update["rules"]["rules"] = [{
        "id": "confirmed", "enabled": True, "priority": 1,
        "text": "If the payee is a confirmed fraudster, decline it as mule activity and keep checking the rest.",
    }]
    assert (await post(client, update))[0] == 200
    status, body = await post(client, event(5, "TRANSFER"))
    assert status == 200
    assert body["facts"] == {"counterparty.confirmed_fraud": True}
    assert body["matched_rules"] == ["confirmed"]


async def test_malformed_json(client):
    for body in (b"{", b"[]", b'{"number":NaN}'):
        response = await client.post("/decide", content=body)
        assert response.status_code == 400
        assert response.json() == {"error": "MALFORMED_JSON"}
