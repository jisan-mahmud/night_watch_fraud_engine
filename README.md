# Night Watch AI

**Byte City AI Hackathon · RUET CSE Fest 2K27 · Mission 01 Online Preliminary**

Night Watch AI is a Django ASGI backend for a simulated banking night. It processes synthetic banking events in sequence, compiles the risk desk's English rules, and applies the resulting decisions to an isolated ledger for each night.

## 01 · Local setup

Use the commands below from the repository root.

Use Python 3.12 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked --python 3.12
uv run python manage.py check
uv run uvicorn config.asgi:application --workers 1
```

The local server defaults to `http://127.0.0.1:8000`. Keep it running while you send requests from another terminal. [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/)

## 02 · API contract

| Method | Path | Reply |
| --- | --- | --- |
| GET | `/health` | HTTP 200 with `{"status":"ok"}` |
| POST | `/decide` | Direct JSON response for one event. See [Night 0](docs/Night_Watch_Night_0.json) for valid payloads and exact response examples. |

Start with a `SESSION_START` at sequence 1. It carries the opening balances, HOLD capacity, gap timeout, and initial English ruleset. The commands below check health and send the official Night 0 fixture over HTTP.

```sh
curl -fsS http://127.0.0.1:8000/health
uv run python scripts/replay_night.py --url http://127.0.0.1:8000
```

A successful `SESSION_START` returns HTTP 200 with this acknowledgment.

```json
{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}
```

An event arriving after its sequence was skipped returns HTTP 409 with `{"error":"STALE_SEQ"}`.

## 03 · Processing and rule compilation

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

## 04 · Verification

Run the replay and smoke tests against the running app. Use a fresh server for a replay that exercises the original event processing path.

```sh
uv run pytest -q
uv run python scripts/smoke_test.py http://127.0.0.1:8000
uv run python -m scripts.benchmark
docker compose -f docker-compose.local.yaml up --build
```

The local Uvicorn run passed all 41 Night 0 checks and all 181 benchmark requests. Public deployment, a live model provider, and hidden grader results remain unverified. [Implementation report](docs/IMPLEMENTATION_REPORT.md) · [Requirements matrix](docs/REQUIREMENTS_MATRIX.md) · [Architecture](docs/ARCHITECTURE.md)

## 05 · Deployment and submission

- Deploy a single Uvicorn worker behind Nginx, configure the production environment from `.env.example`, and verify `/health` and `/decide` from outside the host. Sessions and cached responses live in memory and are lost on restart. [HTTPS deployment guide](docs/DEPLOYMENT.md)
- Submit the public HTTPS base URL, the GitHub repository with organizer access, the exact deployed commit hash, and the explanation video. The Mission 01 deadline shown in the problem statement is 10:00 PM Bangladesh time on December 10, 2026. Keep the submitted version unchanged after the deadline. [Byte City Rulebook, §3.1](https://csefest.ruet.ac.bd/media/documents/2026-12/968f6c68-e94f-43de-a58d-06efd47c7ff7.pdf#page=5)
- The Night Watch problem statement specifies a 48-hour grading window and an eight-second limit per decision request. The general rulebook asks teams to keep the service online and unchanged until finalist announcements. [Byte City Rulebook, §3.1](https://csefest.ruet.ac.bd/media/documents/2026-12/968f6c68-e94f-43de-a58d-06efd47c7ff7.pdf#page=5)

## 06 · Tech stack and credits

| Component | Used for |
| --- | --- |
| Python 3.12 and asyncio | Event coordination and banking logic |
| Django 5.2 and Uvicorn | Async API views and ASGI serving |
| HTTPX | HTTP replay, integration tests, and optional model calls |
| Pytest, pytest-django, and pytest-asyncio | Automated verification |
| uv, Docker, Nginx, and GitHub Actions | Dependency locking, packaging, HTTPS proxying, and CI |
| Night Watch Rule Language and Night 0 | Organizer-provided keyword reference and sample dataset |

**AI tools.** OpenAI Codex assisted with implementation, testing, and documentation. Runtime rule compilation uses a deterministic parser by default. The optional model is selected by the operator through the environment settings documented above.

**Interpretation.** The implementation uses DECLINE > HOLD > APPROVE when matching rules disagree. Deterministic translation coverage is limited to supported wording and the tested examples. [Requirements matrix](docs/REQUIREMENTS_MATRIX.md)
