# Requirements matrix

Reviewed the 17-page Night Watch Problem Statement, the 16-page Night Watch Rule Language, and all seven deliveries in Night 0. The downloaded problem set contained those three files. The general Byte City rulebook was also consulted for the repository and AI-assistance disclosure requirements.

| Source | Behavior and implementation | Verification |
| --- | --- | --- |
| Problem §§2, 5 | Async `GET /health` and `POST /decide` in `config/view.py` and `config/asgi.py` | ASGI health test, Night 0, and Uvicorn smoke checks |
| Problem §§6, 8.4 | Isolation, sequence buffering, asynchronous gaps, late arrivals, idempotency and mismatch in `nightwatch/engine.py` | Delivery identity, 30-request burst, gap, and cancellation tests |
| Problem §§7–8 | All 15 event schemas, strict input checks, unknown accounts, official responses and error statuses in `nightwatch/validation.py`, `nightwatch/engine.py` and `config/view.py` | Night 0, malformed JSON, validation replacement, and ledger scenario tests |
| Problem §§9–10 | Rule replacement, incoming and outgoing ledger, frozen and insufficient funds bypasses, hourly holds, internal transfers and analyst verdicts in `nightwatch/engine.py` | Night 0, failed compilation, internal transfer hold resolution, confirmed fraud, freeze, and credit tests |
| Rule Language §§1.1–1.4 | Rule order, disabled rules, defaults, STOP, AST and all operators in `nightwatch/rules.py` | Priority and STOP, compiler variants, empty groups, and 19 operator cases |
| Rule Language §§1.5–1.6 and §2 | Event paths, eight built-ins and 49 expanded historical keywords in `nightwatch/features.py` | Inventory, windows, built-ins, and Night 0 assertions |
| Rule Language §§1.7–1.8 | English compiler, optional model fallback, atomic activation, failure consumption and caching in `nightwatch/rules.py` and `nightwatch/engine.py` | Alternative Night 0 wording, compiler variants, mocked provider failure, and cached 422 |
| Problem §§11–14 | Official field replay, 30-request scenarios, readiness, and single-worker deployment configuration | Local replay, smoke tests and benchmark. Hidden scoring and public uptime require external evaluation. |

## Interpretation

The official documents do not specify how to resolve conflicting matching decisions. `resolve_matches` applies DECLINE > HOLD > APPROVE, preserves unique reasons in evaluation order, and records every evaluated match. The default applies when no rule matches.

Duplicate identity compares the entire original JSON payload, including unknown fields. Unknown fields are ignored when applying actions or computing facts. A sequence outside the session lifecycle is handled as stale, while an identical cached delivery can still retrieve its original response after session end. Timestamps must strictly increase by sequence. An out-of-order request whose timestamp is found invalid when it reaches processing is rejected without consuming its own sequence.

The historical feature inventory is complete for the published table. English paraphrase coverage is separate and remains limited to supported deterministic wording or successful fallback translation.
