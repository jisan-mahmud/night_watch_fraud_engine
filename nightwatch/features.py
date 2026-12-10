from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta

from .validation import EVENTS, OUT, first_seen


def get(event, path):
    for part in path.split("."):
        if not isinstance(event, dict):
            return None
        event = event.get(part)
    return event


def schema_paths(schema, prefix=""):
    for key, value in schema.items():
        path = prefix + key.rstrip("?*")
        if isinstance(value, dict):
            yield from schema_paths(value, path + ".")
        else:
            yield "event." + path


EVENT_FIELDS = {"event.type"} | {
    path for kind, fields in EVENTS.items()
    if kind not in ("SESSION_START", "SESSION_END", "RULES_UPDATE")
    for path in schema_paths(fields)
}
BUILTINS = {
    "account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new", "counterparty.first_seen_days", "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
}


@dataclass(frozen=True)
class Feature:
    key: str
    types: tuple[str, ...]
    window: int | None
    operation: str = "count"
    value: str | None = None
    include: bool = False
    filter: tuple | None = None

    @property
    def default(self):
        return 0 if self.operation in ("count", "distinct", "sum") else None

    def accepts(self, event):
        if event["type"] not in self.types:
            return False
        if not self.filter:
            return True
        path, op, threshold = self.filter
        value = get(event, path)
        if op == "eq":
            return type(value) is type(threshold) and value == threshold
        return type(value) is int and (value >= threshold if op == "gte" else value <= threshold)


ACCOUNT = "account_id"
CUSTOMER = "customer.id"
DEVICE = "device_id"
CARD = "card_id"
PAYEE = "counterparty.account_id"
AMOUNT = "amount"
LOGIN = ("LOGIN",)
TRANSFER = ("TRANSFER",)
CASH = ("MFS_CASHOUT",)
CARDS = ("CARD_TXN",)
RESET = ("PASSWORD_RESET",)
CHANGE = ("DEVICE_CHANGE",)
FAILED = ("success", "eq", False)

FEATURES = {
    "agents_90m": Feature(ACCOUNT, CASH, 90, "distinct", "agent_id", True),
    "bills_20m": Feature(ACCOUNT, ("BILL_PAY",), 20),
    "card_30m": Feature(CARD, CARDS, 30),
    "card_cnt_5m": Feature(CARD, CARDS, 5),
    "card_count_10m": Feature(CARD, CARDS, 10),
    "card_max_120m": Feature(CARD, CARDS, 120, "max", AMOUNT, True),
    "card_max_30m": Feature(CARD, CARDS, 30, "max", AMOUNT),
    "card_txn_15m": Feature(CARD, CARDS, 15),
    "cash_count_60m": Feature(CUSTOMER, CASH, 60),
    "cash_max_45m": Feature(ACCOUNT, CASH, 45, "max", AMOUNT),
    "cashouts_10m": Feature(ACCOUNT, CASH, 10),
    "cp_senders_30m": Feature(PAYEE, TRANSFER, 30, "distinct", ACCOUNT, True),
    "cust_amt_60m": Feature(CUSTOMER, TRANSFER + LOGIN, 60, "sum", AMOUNT),
    "dev_big_60m": Feature(DEVICE, TRANSFER + CASH, 60, filter=(AMOUNT, "gte", 10000)),
    "dev_fail_30m": Feature(DEVICE, LOGIN, 30, filter=FAILED),
    "dev_people_60m": Feature(DEVICE, LOGIN + TRANSFER, 60, "distinct", CUSTOMER),
    "devices_60m": Feature(CUSTOMER, LOGIN, 60, "distinct", DEVICE),
    "failed_25m": Feature(CUSTOMER, LOGIN, 25, filter=FAILED),
    "last_memo": Feature(ACCOUNT, TRANSFER, None, "latest", "memo"),
    "last_out_memo": Feature(ACCOUNT, TRANSFER + CASH, None, "latest", "memo"),
    "last_reset_method": Feature(CUSTOMER, RESET, None, "latest", "method"),
    "mins_since_device_change": Feature(CUSTOMER, CHANGE, None, "minutes"),
    "mins_since_fail": Feature(CUSTOMER, LOGIN, None, "minutes", filter=FAILED),
    "mins_since_login": Feature(CUSTOMER, LOGIN, None, "minutes", filter=("success", "eq", True)),
    "mins_since_out": Feature(ACCOUNT, OUT, None, "minutes"),
    "mins_since_reset": Feature(CUSTOMER, RESET, None, "minutes"),
    "mins_since_sim_swap": Feature(CUSTOMER, ("SIM_SWAP",), None, "minutes"),
    "new_device": Feature(CUSTOMER, CHANGE, None, "latest", "new_device_id"),
    "out_cnt_60m": Feature(ACCOUNT, OUT, 60),
    "out_new_sum_90m": Feature(
        ACCOUNT, TRANSFER, 90, "sum", AMOUNT, filter=("counterparty.first_seen", "eq", None),
    ),
    "out_sum_30m_inc": Feature(ACCOUNT, OUT, 30, "sum", AMOUNT, True),
    "payers_60m": Feature(PAYEE, TRANSFER, 60, "distinct", ACCOUNT),
    "senders_15m": Feature(PAYEE, TRANSFER, 15, "distinct", ACCOUNT, True),
    "senders_to_cp_60m": Feature(PAYEE, TRANSFER, 60, "distinct", ACCOUNT, True),
    "small_card_10m": Feature(CARD, CARDS, 10, filter=(AMOUNT, "lte", 100)),
    "tr_max_60m": Feature(ACCOUNT, TRANSFER, 60, "max", AMOUNT),
    **{f"failed_logins_{n}m": Feature(CUSTOMER, LOGIN, n, filter=FAILED) for n in (20, 30, 45, 60)},
    **{f"out_count_{n}m": Feature(ACCOUNT, OUT, n) for n in (10, 15, 20, 25, 30)},
    **{f"out_sum_{n}m": Feature(ACCOUNT, OUT, n, "sum", AMOUNT) for n in (15, 30, 60, 90)},
}
FEATURES = {"f." + key: feature for key, feature in FEATURES.items()}
INDEX_KEYS = {feature.key for feature in FEATURES.values()}


class History:
    def __init__(self):
        self.streams = defaultdict(list)
        self.beneficiaries = {}

    def add(self, event):
        for key in INDEX_KEYS:
            value = get(event, key)
            if value is not None:
                self.streams[key, value].append(event)
        if event["type"] == "BENEFICIARY_ADD":
            self.beneficiaries[event["customer"]["id"], event["beneficiary"]["account_id"]] = event["time"]

    def calculate(self, spec, event):
        value = get(event, spec.key)
        if value is None:
            return None
        stream = self.streams.get((spec.key, value), ())
        now = event["time"]
        if spec.window is None:
            for earlier in reversed(stream):
                if spec.accepts(earlier):
                    if spec.operation == "minutes":
                        return (now - earlier["time"]) // timedelta(minutes=1)
                    return get(earlier, spec.value)
            return None
        start = bisect_left(stream, now - timedelta(minutes=spec.window), key=lambda item: item["time"])
        end = bisect_right(stream, now, lo=start, key=lambda item: item["time"])
        matches = [stream[i] for i in range(start, end) if spec.accepts(stream[i])]
        if spec.include and spec.accepts(event):
            matches.append(event)
        if spec.operation == "count":
            return len(matches)
        values = [get(item, spec.value) for item in matches]
        values = [value for value in values if value is not None]
        if spec.operation == "distinct":
            return len({(type(value), value) for value in values})
        if spec.operation == "sum":
            return sum(values)
        return max(values, default=None)


def facts_for(names, event, balance, fraud, history):
    customer = event["customer"]
    now = event["time"]
    result = {
        "account.balance": balance,
        "txn.hour": now.hour,
        "txn.geo_is_home": event["geo"] == customer["home_geo"] if "geo" in event else None,
        "txn.amount_pct_of_monthly_avg": event["amount"] * 100 // max(1, customer["avg_monthly_out"]),
    }
    if event["type"] == "TRANSFER":
        party = event["counterparty"]
        seen = party["first_seen"]
        added = history.beneficiaries.get((customer["id"], party["account_id"]))
        result.update({
            "counterparty.is_new": seen is None,
            "counterparty.first_seen_days": (now.date() - first_seen(seen)).days if seen else None,
            "counterparty.confirmed_fraud": party["account_id"] in fraud,
            "counterparty.mins_since_beneficiary_add": (now - added) // timedelta(minutes=1) if added else None,
        })
    return {
        name: history.calculate(FEATURES[name], event) if name in FEATURES else result.get(name)
        for name in names if name in BUILTINS or name in FEATURES
    }
