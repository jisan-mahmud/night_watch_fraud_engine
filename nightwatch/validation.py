import json
import re
from datetime import date, datetime

OUT = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
IN = ("SALARY_CREDIT", "REMITTANCE_IN")
DECISIONS = ("APPROVE", "HOLD", "DECLINE")
REASONS = {
    "account takeover": "ACCOUNT_TAKEOVER",
    "mule activity": "MULE_ACTIVITY",
    "social engineering scam": "SOCIAL_ENGINEERING_SCAM",
    "card testing": "CARD_TESTING",
    "dormant reactivation": "DORMANT_REACTIVATION",
    "no fraud reason": "NONE",
}


class Invalid(ValueError):
    pass


def timestamp(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+06:00", value):
        raise Invalid("INVALID_FIELD")
    return datetime.fromisoformat(value)


def first_seen(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise Invalid("INVALID_FIELD")
    return date.fromisoformat(value)


def field(value, schema):
    if isinstance(schema, dict):
        if type(value) is not dict:
            raise Invalid("INVALID_FIELD")
        result = {}
        for name, spec in schema.items():
            nullable = name.endswith("?")
            optional = name.endswith("*")
            key = name.rstrip("?*")
            if key not in value and optional:
                continue
            if key not in value or (value[key] is None and not (nullable or optional)):
                raise Invalid("MISSING_FIELD")
            result[key] = None if value[key] is None else field(value[key], spec)
        return result
    if isinstance(schema, list):
        if type(value) is not list:
            raise Invalid("INVALID_FIELD")
        return [field(item, schema[0]) for item in value]
    if isinstance(schema, tuple):
        if type(value) is not str or value not in schema:
            raise Invalid("INVALID_FIELD")
    elif isinstance(schema, type):
        if type(value) is not schema:
            raise Invalid("INVALID_FIELD")
    elif not schema(value):
        raise Invalid("INVALID_FIELD")
    return value


def positive(value):
    return type(value) is int and value > 0


def nonnegative(value):
    return type(value) is int and value >= 0


def valid_time(value):
    return type(value) is str and timestamp(value)


CUSTOMER = {
    "id": str,
    "segment": ("STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"),
    "age_band": ("18-25", "26-35", "36-45", "46-59", "60+"),
    "account_age_days": nonnegative, "last_active_days": nonnegative,
    "avg_monthly_out": nonnegative, "home_geo": str,
}
RULESET = {
    "version": str,
    "default": {"decision": DECISIONS, "reason": tuple(REASONS.values())},
    "rules": [{"id": str, "priority": int, "enabled": bool, "text": str}],
}
CONFIG = {
    "night_start": valid_time, "night_end": valid_time,
    "hold_capacity_per_hour": nonnegative, "gap_timeout_ms": positive,
    "accounts": [{"account_id": str, "customer_id": str, "balance": nonnegative}],
    "rules": RULESET,
}
PARTY = {"account_id": str, "bank": str, "name": str}
MONEY = {"customer": CUSTOMER, "account_id": str, "amount": positive}
EVENTS = {
    "SESSION_START": {"config": CONFIG},
    "SESSION_END": {},
    "LOGIN": {"customer": CUSTOMER, "device_id": str, "geo": str, "success": bool},
    "SIM_SWAP": {"customer": CUSTOMER},
    "DEVICE_CHANGE": {"customer": CUSTOMER, "old_device_id": str, "new_device_id": str},
    "PASSWORD_RESET": {"customer": CUSTOMER, "device_id": str, "method": str},
    "BENEFICIARY_ADD": {"customer": CUSTOMER, "beneficiary": PARTY},
    "TRANSFER": {
        **MONEY, "rail": ("NPSB", "BEFTN", "RTGS", "INTERNAL"), "device_id": str, "geo": str,
        "counterparty": {**PARTY, "first_seen?": lambda value: type(value) is str and first_seen(value)},
        "memo*": str,
    },
    "MFS_CASHOUT": {**MONEY, "agent_id": str, "geo": str, "memo*": str},
    "CARD_TXN": {
        **MONEY, "card_id": str, "entry_mode": ("ONLINE", "POS"),
        "merchant": {"id": str, "category": str, "country": str},
    },
    "BILL_PAY": {**MONEY, "biller_category": str},
    "SALARY_CREDIT": {**MONEY, "source": str},
    "REMITTANCE_IN": {**MONEY, "source_country": str},
    "RULES_UPDATE": {"rules": RULESET},
    "ANALYST_VERDICT": {"ref_seq": positive, "verdict": ("FRAUD", "LEGIT")},
}
ENVELOPE = {"type": str, "session_id": str, "seq": positive, "ts": valid_time, "received_at": valid_time}


def reject_constant(value):
    raise ValueError(value)


def decode(body):
    try:
        raw = json.loads(body, parse_constant=reject_constant)
        if type(raw) is not dict:
            raise ValueError
        canonical = json.dumps(raw, sort_keys=True, ensure_ascii=True, allow_nan=False)
    except (ValueError, RecursionError) as exc:
        raise Invalid("MALFORMED_JSON") from exc
    return raw, canonical


def validate(raw):
    try:
        event = field(raw, ENVELOPE)
        kind = event["type"]
        if kind not in EVENTS:
            raise Invalid("UNKNOWN_TYPE")
        event.update(field(raw, EVENTS[kind]))
        if (event["seq"] == 1) != (kind == "SESSION_START"):
            raise Invalid("INVALID_FIELD")
        event["time"] = timestamp(event["ts"])
        if timestamp(event["received_at"]) < event["time"]:
            raise Invalid("INVALID_FIELD")
        if kind == "SESSION_START":
            config = event["config"]
            accounts = config["accounts"]
            if (config["night_end"] < config["night_start"]
                    or len({a["account_id"] for a in accounts}) != len(accounts)
                    or len({a["customer_id"] for a in accounts}) != len(accounts)):
                raise Invalid("INVALID_FIELD")
            rules = config["rules"]
        else:
            rules = event.get("rules")
        if rules and len({rule["id"] for rule in rules["rules"]}) != len(rules["rules"]):
            raise Invalid("INVALID_FIELD")
        return event
    except Invalid:
        raise
    except ValueError as exc:
        raise Invalid("INVALID_FIELD") from exc
