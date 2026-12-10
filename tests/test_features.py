from datetime import datetime, timedelta

import pytest

from nightwatch.features import FEATURES, History, facts_for

# Rule Language §2 parameterized rows expanded alongside its fixed rows.
INVENTORY = """
agents_90m bills_20m card_30m card_cnt_5m card_count_10m card_max_120m card_max_30m card_txn_15m
cash_count_60m cash_max_45m cashouts_10m cp_senders_30m cust_amt_60m dev_big_60m dev_fail_30m
dev_people_60m devices_60m failed_25m failed_logins_20m failed_logins_30m failed_logins_45m
failed_logins_60m last_memo last_out_memo last_reset_method mins_since_device_change mins_since_fail
mins_since_login mins_since_out mins_since_reset mins_since_sim_swap new_device out_cnt_60m
out_count_10m out_count_15m out_count_20m out_count_25m out_count_30m out_new_sum_90m
out_sum_30m_inc out_sum_15m out_sum_30m out_sum_60m out_sum_90m payers_60m senders_15m
senders_to_cp_60m small_card_10m tr_max_60m
""".split()


def test_inventory():
    assert set(FEATURES) == {"f." + name for name in INVENTORY}


@pytest.mark.parametrize("name", INVENTORY)
def test_feature_window_boundary_key_and_current_event(name):
    spec = FEATURES["f." + name]
    now = datetime.fromisoformat("2026-12-11T00:00:00+06:00")
    event = {
        "type": spec.types[0], "time": now, "account_id": "A", "device_id": "D",
        "customer": {"id": "C"}, "agent_id": "M", "card_id": "K", "counterparty": {"account_id": "P"},
        "amount": 25, "memo": "", "method": "CONTACT", "new_device_id": "new", "success": False,
    }
    if spec.filter:
        path, op, threshold = spec.filter
        if "." not in path:
            event[path] = threshold
    history = History()
    age = timedelta(minutes=spec.window or 10)
    previous = {**event, "time": now - age}
    history.add({**previous, "time": previous["time"] - timedelta(seconds=1)})
    history.add(previous)
    expected = {
        "count": 1 if spec.window is not None else spec.default,
        "distinct": 1,
        "max": event["amount"],
        "sum": event["amount"] * (2 if spec.include else 1),
        "latest": event.get(spec.value),
        "minutes": 10,
    }[spec.operation]
    assert history.calculate(spec, event) == expected
    assert history.calculate(spec, {"type": event["type"], "time": now}) is None


def test_builtins_calendar_beneficiary_and_fraud():
    now = datetime.fromisoformat("2026-12-11T00:00:10+06:00")
    event = {
        "type": "TRANSFER", "time": now, "geo": "Dhaka", "amount": 210,
        "customer": {"id": "C", "avg_monthly_out": 400, "home_geo": "Dhaka"},
        "counterparty": {"account_id": "X", "first_seen": "2026-12-10"},
    }
    history = History()
    history.add({
        "type": "BENEFICIARY_ADD", "time": now - timedelta(seconds=90),
        "customer": {"id": "C"}, "beneficiary": {"account_id": "X"},
    })
    expected = {
        "account.balance": 1_000_000, "txn.hour": 0, "txn.geo_is_home": True,
        "txn.amount_pct_of_monthly_avg": 52, "counterparty.is_new": False,
        "counterparty.first_seen_days": 1, "counterparty.confirmed_fraud": True,
        "counterparty.mins_since_beneficiary_add": 1,
    }
    assert facts_for(expected, event, 1_000_000, {"X"}, history) == expected
