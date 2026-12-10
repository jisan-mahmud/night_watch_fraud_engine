import argparse
import asyncio
import json
from itertools import groupby
from pathlib import Path

import httpx

FIXTURE = Path(__file__).resolve().parents[1] / "docs" / "Night_Watch_Night_0.json"


async def replay(client, fixture=FIXTURE):
    night = json.loads(fixture.read_text())
    checks = 0
    failures = []

    async def send(delivery):
        nonlocal checks
        event = delivery["event"]
        response = await client.post("/decide", json=event)
        seq = event["seq"]
        checks += 1
        if response.status_code != delivery["status"]:
            failures.append(f"seq {seq} status expected {delivery['status']} got {response.status_code}")
        try:
            actual = response.json()
        except ValueError:
            failures.append(f"seq {seq} returned a non-JSON response")
            return
        expected = delivery["body"]
        for key, value in expected.items():
            if key == "explanation":
                checks += 1
                if not isinstance(actual.get(key), str) or not actual[key]:
                    failures.append(f"seq {seq} explanation missing")
                continue
            entries = [(key, value, actual.get(key))]
            if key == "facts" and isinstance(actual.get(key), dict):
                entries = [(f"facts.{name}", expected_fact, actual[key].get(name))
                           for name, expected_fact in value.items()]
            for name, expected_value, actual_value in entries:
                checks += 1
                if type(actual_value) is not type(expected_value) or actual_value != expected_value:
                    failures.append(f"seq {seq} {name} expected {expected_value!r} got {actual_value!r}")

    for (kind, block), deliveries in groupby(night["deliveries"], lambda x: (x["wave"], x.get("block"))):
        batch = list(deliveries)
        if kind == "seq":
            for delivery in batch:
                await send(delivery)
            continue
        if kind == "ooo":
            order = night["waves"][block]["order"]
            rank = {seq: index for index, seq in enumerate(order)}
            batch.sort(key=lambda delivery: rank[delivery["event"]["seq"]])

        async def stagger(delivery, delay):
            await asyncio.sleep(delay)
            await send(delivery)

        await asyncio.gather(*(stagger(delivery, .02 * index if kind == "ooo" else 0)
                               for index, delivery in enumerate(batch)))
    return checks, failures


async def main(args):
    async with httpx.AsyncClient(base_url=args.url, timeout=8) as client:
        checks, failures = await replay(client, args.fixture)
    for failure in failures:
        print(failure)
    print(f"{checks} checks, {len(failures)} failures")
    return bool(failures)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    raise SystemExit(asyncio.run(main(parser.parse_args())))
