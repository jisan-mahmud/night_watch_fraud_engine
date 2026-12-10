# Architecture

Django exposes two asynchronous views. The request layer checks JSON and normalizes known fields into a business event. The canonical original JSON remains available for duplicate comparison, with object key order ignored. Unknown fields have no effect on banking logic.

A single asyncio task drains each session. It owns all sequence advancement and ledger mutations. Future deliveries wait on shielded futures while the worker waits for the expected sequence or a gap timeout. Sessions can progress independently during gap waits and external rule compilation. Successfully processed payloads and their replies are retained for the service lifetime.

The registry defines each historical feature by event type, grouping path, filter, time window, aggregate, and current-event inclusion. The history indexes maintain separate ordered streams for account, customer, card, device, and payee. Window lookup uses binary search on the applicable stream. Balance reads and historical features are calculated before each eligible transaction is applied. Features on declined and held attempts are still recorded for future rule evaluation.

Rules compile on session start or update. The compiler caches translations independently of a ruleset's IDs and priorities. The evaluator visits enabled rules by ascending priority and ID, applies STOP on a match, and returns the facts used by all enabled rules. The ledger applies the final decision and prevents duplicate holds, releases, and internal credits through ordered processing and response caching.

Calendar rules use the event's verified UTC+06:00 timestamp. Gap waits and compiler deadlines use monotonic time.
