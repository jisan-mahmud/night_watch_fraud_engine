import argparse

import httpx

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=8) as client:
        health = client.get("/health")
        invalid = client.post("/decide", content=b"{")
        if health.status_code != 200 or health.json() != {"status": "ok"}:
            raise SystemExit("Health contract failed")
        if invalid.status_code != 400 or invalid.json() != {"error": "MALFORMED_JSON"}:
            raise SystemExit("Invalid JSON contract failed")
    print("Health and decide smoke checks passed")
