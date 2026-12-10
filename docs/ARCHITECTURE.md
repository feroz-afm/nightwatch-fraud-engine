# Architecture notes

## Life of one event

1. **Parse and validate** (`app/validate.py`). The body must be a JSON object; every event type has its own table of required fields, types and enums. Timestamps must be ISO-8601 with `+06:00` (Asia/Dhaka).
2. **Find the night.** `SESSION_START` creates a `Session`; any other event for an unknown `session_id` is `UNKNOWN_SESSION`.
3. **Idempotency.** The payload key is the event without `received_at`, as sorted JSON. If that `seq` already has an answer, the same answer is returned; a different payload gets `409 PAYLOAD_MISMATCH`. A copy of a `seq` still waiting in the queue joins the same future.
4. **Queue.** The event is parked in `pending[seq]`, and `pump()` processes every event that is next in line, under the session lock.
5. **Gap timer.** If the next `seq` is missing, `gap_wait()` waits `gap_timeout_ms`, then gives it up and moves on. A late copy of a given-up `seq` gets `409 STALE_SEQ`.
6. **Process** (`process()`), then store `(payload_key, status, body)` in `results[seq]` and resolve the future.

## Session state

| Field | Holds |
|---|---|
| `accounts`, `avail` | Account config and available balances |
| `holds` | Open holds by `seq` (amount, account, payee, rail) |
| `hold_count` | Final HOLD decisions per Dhaka clock hour |
| `frozen` | Accounts frozen for the rest of the night |
| `fraud_payees` | Payees confirmed as fraudsters by an analyst |
| `ruleset`, `rules_seq` | The compiled ruleset in force and the `seq` that installed it |
| `history`, `events` | Every processed event, in `seq` order, for features |
| `results`, `pending` | Stored answers and events waiting their turn |

## Rule compiling and the time limit

```
ruleset arrives ──► prewarm(): compile starts now (cache → batch → per-rule parallel, hedged)
        │
its turn in the queue ──► install_rules(): wait up to 7 s after arrival
        │                     ├─ ready  → install, ACK
        │                     └─ not yet → 422, and install in the background when ready
        ▼                                 (only if no newer ruleset was installed meanwhile)
later events use the ruleset in force
```

## Why one worker

All state is in memory and per session. Several workers would split one night across processes, so `run.py` starts Uvicorn with `workers=1`. asyncio gives the concurrency.
