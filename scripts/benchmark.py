import argparse
import asyncio
import copy
import json
import math
import statistics
import time
import uuid
from datetime import datetime, timedelta

import httpx

from scripts.replay_night import FIXTURE
from nightwatch.features import FEATURES, History
from nightwatch.rules import deterministic
from nightwatch.validation import validate


def metrics(times):
    times = sorted(times)
    return {
        "mean_ms": round(statistics.mean(times) * 1000, 3),
        **{f"p{p}_ms": round(times[math.ceil(p * len(times) / 100) - 1] * 1000, 3)
           for p in (50, 95, 99, 100)},
    }


async def benchmark(url):
    fixture = [item["event"] for item in json.loads(FIXTURE.read_text())["deliveries"]]
    first, payment = fixture[0], fixture[5]
    origin = datetime.fromisoformat(first["ts"])
    prefix = uuid.uuid4().hex
    measurements = {}

    def event(name, seq, template=payment, **fields):
        payload = copy.deepcopy(template)
        stamp = (origin + timedelta(seconds=seq)).isoformat()
        payload.update(session_id=f"{prefix}-{name}", seq=seq, ts=stamp, received_at=stamp, **fields)
        return payload

    async with httpx.AsyncClient(base_url=url, timeout=8) as client:
        async def send(payload):
            start = time.perf_counter()
            try:
                response = await client.post("/decide", json=payload)
                return time.perf_counter() - start, response.status_code == 200
            except httpx.HTTPError:
                return time.perf_counter() - start, False

        async def run(name, payloads, concurrent=False):
            start = time.perf_counter()
            if concurrent:
                result = await asyncio.gather(*(send(payload) for payload in payloads))
            else:
                result = [await send(payload) for payload in payloads]
            elapsed = time.perf_counter() - start
            times, outcomes = zip(*result)
            measurements[name] = {
                "requests": len(result), "successful": sum(outcomes), "failed": len(outcomes) - sum(outcomes),
                "requests_per_second": round(len(result) / elapsed, 2), **metrics(times),
            }

        for name in ("sequential", "burst", "duplicate", "out_of_order", "gap", "rule_updates"):
            assert (await send(event(name, 1, first)))[1]
        await run("sequential", [event("sequential", seq) for seq in range(2, 32)])
        await run("independent_sessions", [event(f"independent-{seq}", 1, first) for seq in range(30)], True)
        await run("same_account_burst", [event("burst", seq) for seq in range(2, 32)], True)
        await run("duplicates", [event("duplicate", 2) for _ in range(30)], True)
        await run("out_of_order", [event("out_of_order", seq) for seq in range(31, 1, -1)], True)
        await run("intentional_gap", [event("gap", 3)])
        await run("rule_updates", [event("rule_updates", seq, fixture[4]) for seq in range(2, 32)])

    compile_times = []
    history = History()
    outgoing = validate(payment)
    for index in range(100):
        earlier = {**outgoing, "time": outgoing["time"] - timedelta(seconds=100 - index)}
        history.add(earlier)
    feature_times = []
    for _ in range(100):
        deterministic.cache_clear()
        start = time.perf_counter()
        deterministic(first["config"]["rules"]["rules"][0]["text"])
        compile_times.append(time.perf_counter() - start)
        start = time.perf_counter()
        for spec in FEATURES.values():
            history.calculate(spec, outgoing)
        feature_times.append(time.perf_counter() - start)
    measurements["cold_rule_translation"] = metrics(compile_times)
    measurements["feature_registry_batch"] = metrics(feature_times)
    print(json.dumps(measurements, indent=2))
    return any(row.get("failed", 0) for row in measurements.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    raise SystemExit(asyncio.run(benchmark(parser.parse_args().url)))
