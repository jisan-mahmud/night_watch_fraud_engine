# Night Watch AI

Night Watch AI is a Django ASGI backend for Mission 01 of the RUET CSE Fest 2K27 Byte City AI Hackathon. It processes synthetic banking events in sequence, compiles the risk desk's English rules, and applies the resulting decisions to an isolated ledger for each night.

## Run locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked --python 3.12
uv run python manage.py check
uv run uvicorn config.asgi:application --workers 1
```

| Method | Path | Reply |
| --- | --- | --- |
| GET | `/health` | HTTP 200 with `{"status":"ok"}` |
| POST | `/decide` | Direct JSON response for one event. See [Night 0](docs/Night_Watch_Night_0.json) for valid payloads and exact response examples. |

Start with a `SESSION_START` at sequence 1. A valid non-money event normally returns:

```json
{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}
```

An event arriving after its sequence was skipped returns HTTP 409 with `{"error":"STALE_SEQ"}`.

## How events are processed

```mermaid
flowchart LR
    API[Async Django view] --> V[JSON and schema validation]
    V --> S[Session delivery coordinator]
    S --> R[Cached response or ordered event]
    R --> B[Bank ledger and rule engine]
    B --> H[Session history indexes]
    H --> B
```

```mermaid
flowchart TD
    A[Ordered money event] --> B{Incoming credit?}
    B -- Yes --> C[Credit and approve]
    B -- No --> D{Frozen or insufficient funds?}
    D -- Yes --> E[System decline]
    D -- No --> F[Evaluate compiled rules]
    F --> G[Check HOLD capacity and apply FREEZE]
    G --> H[Apply ledger effects]
    H --> I[Cache response and index event]
    C --> I
    E --> I
```

The coordinator caches responses by session and sequence, buffers out-of-order requests, and lets pending duplicates await the same response. The ledger reserves HOLD amounts and lets analyst verdicts release or capture those reservations. Rule updates replace the active ruleset after successful compilation. Indexed history remains available to the replacement rules.

The deterministic compiler understands supported English phrasing and preserves quoted literals. Set `LLM_URL`, `LLM_MODEL` and optionally `LLM_API_KEY` to enable fallback through a compatible chat-completions endpoint. The fallback receives rule text and the official keyword reference. Transaction payloads stay in the service. Both translation paths produce a validated AST for deterministic evaluation.

## Run verification

```sh
uv run pytest -q
uv run python scripts/replay_night.py
uv run python scripts/smoke_test.py http://127.0.0.1:8000
uv run python -m scripts.benchmark
docker compose -f docker-compose.local.yaml up --build
```

See [architecture](docs/ARCHITECTURE.md), [requirements coverage](docs/REQUIREMENTS_MATRIX.md), [measured results](docs/IMPLEMENTATION_REPORT.md), and [HTTPS deployment](docs/DEPLOYMENT.md).

Sessions and responses live in memory and require a single worker. A process restart loses active sessions. The deterministic compiler's coverage of arbitrary paraphrases is unverified. The official specification leaves conflicting matched decisions underspecified. The precedence used here is documented in the requirements matrix.

Django, Uvicorn, and HTTPX are used at runtime. Pytest, pytest-django, and pytest-asyncio are used in verification. OpenAI Codex assisted with implementation, testing, and documentation.
