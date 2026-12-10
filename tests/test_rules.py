import pytest

from nightwatch.rules import Compiler, compare, deterministic, validate_ast


@pytest.mark.parametrize(("fact", "op", "value", "expected"), [
    (True, "eq", 1, False), (True, "neq", 1, False), (None, "neq", True, False),
    (None, "is_missing", None, True), ("", "is_missing", None, False),
    ("Hi", "eq", "hi", False), (" A", "eq", "A", False),
    (2**50, "gt", 2**40, True), (2**50, "gte", 2**50, True),
    (2, "lt", 3, True), (3, "lte", 3, True), (False, "lte", 3, False),
    (1, "in", [True], False), (1, "not_in", [True], True),
    (1, "in", [], False), (1, "not_in", [], True), (None, "not_in", [], False),
    ("Cafe\u0301 টাকা", "contains_any", ["CAFÉ", "কথা"], True),
    ("", "contains_any", [""], True), ("hi", "contains_any", [], False),
])
def test_operators(fact, op, value, expected):
    assert compare(fact, op, value) is expected


@pytest.mark.parametrize(("condition", "event", "expected"), [
    ("the amount is at least 5000000000", {"amount": 5000000000}, True),
    ('the memo contains any of these, ignoring case: "or" or "টাকা"', {"memo": "টাকা"}, True),
    ('the memo is none of these: "BD"', {"memo": "bd"}, True),
    ('the memo equals "  HOLD it  "', {"memo": "  HOLD it  "}, True),
    ("the transfer rail is one of RTGS or INTERNAL", {"rail": "INTERNAL"}, True),
    ("the risk score is missing or null", {}, True),
    ("the amount is one of an empty list of values, which is never true", {"amount": 1}, False),
    ("all of an empty list of conditions are met, which is always true", {}, True),
    ("any of an empty list of conditions are met, which is never true", {}, False),
    ("it is not the case that both the amount equals 1 and the memo equals \"yes\"", {"amount": 1}, True),
    ("both the amount equals 1 and (either the memo equals \"a\" or the memo equals \"b\")",
     {"amount": 1, "memo": "b"}, True),
])
def test_compiler_variants(condition, event, expected):
    source = f"Hold it as mule activity if {condition}. Keep checking the rest."
    rule = deterministic(source)
    assert rule.when.matches(event, {}) is expected
    assert (rule.decision, rule.reason, rule.stop) == ("HOLD", "MULE_ACTIVITY", False)


def test_empty_groups_and_missing_negation():
    for ast, result in [
        ({"all": []}, True), ({"any": []}, False),
        ({"not": {"fact": "f.unknown", "op": "neq", "value": 42}}, True),
    ]:
        assert validate_ast(ast).matches({}, {}) is result


async def test_priority_disabled_and_stop():
    rules = {
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {"id": "Z", "priority": 1, "enabled": True,
             "text": "If the amount equals 1, decline it as card testing and keep checking the rest."},
            {"id": "A", "priority": 1, "enabled": True,
             "text": "If the amount equals 1, hold it as mule activity and don't check any further rules."},
            {"id": "B", "priority": 0, "enabled": False, "text": "Unparseable"},
        ],
    }
    import asyncio
    compiled = await Compiler().compile(rules, asyncio.get_running_loop().time() + 1)
    assert compiled.evaluate({"amount": 1}, {}) == ("HOLD", ["MULE_ACTIVITY"], ["A"], False)
    assert compiled.evaluate({"amount": 2}, {}) == ("APPROVE", ["NONE"], [], False)


async def test_model_fallback_and_http_failure(monkeypatch):
    import asyncio
    import json

    import httpx

    from nightwatch.rules import CompilationError

    compiler = Compiler()
    compiler.url = "https://model.invalid/chat"
    compiler.model = "model"
    seen = []

    def respond(request):
        seen.append(json.loads(request.content))
        if len(seen) > 1:
            return httpx.Response(503)
        translation = {
            "when": {"fact": "event.amount", "op": "gte", "value": 9000},
            "decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False, "stop": False,
        }
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(translation)}}]})

    compiler.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    try:
        raw = {
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": "one", "priority": 0, "enabled": True, "text": "Unparsed first variant"}],
        }
        deadline = asyncio.get_running_loop().time() + 2
        rules = await compiler.compile(raw, deadline)
        assert rules.evaluate({"amount": 9000}, {})[0] == "HOLD"
        assert await compiler.compile(raw, deadline) == rules
        assert len(seen) == 1
        assert "f.cp_senders_30m" in seen[0]["messages"][0]["content"]
        raw["rules"][0]["text"] = "Unparsed second variant"
        with pytest.raises(CompilationError):
            await compiler.compile(raw, deadline)
    finally:
        await compiler.close()
