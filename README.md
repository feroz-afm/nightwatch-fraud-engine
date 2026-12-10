# Night Watch: Byte City Bank's real-time rule engine

Mission 01 (online preliminary) of the **Byte City AI Hackathon, RUET CSE Fest 2K27**.

**Team: Epoch Zero**

One HTTP service that receives the events of many simulated banking nights, keeps each night's bank state, turns the risk desk's **spoken-English fraud rules** into exact rules with an LLM, and returns the one correct decision for every event.

| Method | Path | What it does |
|---|---|---|
| `GET` | `/health` | `{"status":"ok"}` |
| `POST` | `/decide` | one event in, one decision out (APPROVE / HOLD / DECLINE / ACK, or an error) |

## How it works

```
POST /decide
   │
   ├─ 1. validate        → 400 MALFORMED_JSON / MISSING_FIELD / INVALID_FIELD / UNKNOWN_TYPE / UNKNOWN_SESSION / UNKNOWN_ACCOUNT
   ├─ 2. idempotency     → same seq + same payload: the stored answer · different payload: 409 PAYLOAD_MISMATCH
   ├─ 3. ordering        → per-session queue by seq; a hole waits gap_timeout_ms, then is given up (late copy: 409 STALE_SEQ)
   └─ 4. process in seq order
          SESSION_START / RULES_UPDATE → LLM compiles every enabled rule text (cached, in parallel) → ACK or 422
          money in        → credit, APPROVE
          money out       → frozen? → funds? → rule engine → hold capacity → freeze → apply & store
          ANALYST_VERDICT → release / capture the hold, mark the payee as a confirmed fraudster
          other events    → ACK (kept in the night's history for features)
```

### The AI part: compiling the desk's English
`app/compiler.py` sends each rule text to an LLM with the full keyword table and the desk's speaking conventions (`app/prompt.py`) and asks for the exact JSON rule (`when`, `decision`, `reason`, `freeze`, `stop`). The answer is checked structurally (`app/rules.py: check_compiled`), retried on failure, and cached by text hash in memory and on disk, so a text is translated once. Compilation starts the moment a ruleset arrives, before its turn in the queue, to stay inside the 8-second limit.

### Facts and features
`app/features.py` implements every built-in fact and every feature of the keyword table (counts, sums, maxima, distinct counts and "minutes since"), each with its own event types, shared key, window (both ends included) and whether the current event counts. Missing facts follow the language exactly: every operator except `is_missing` is false on a missing fact, and booleans are never numbers.

### Rule engine
Rules run by `priority`, ties by `id`; disabled rules are skipped; a matching `stop` rule ends evaluation. `facts` reports every built-in fact and feature that an enabled rule reads. When several non-stop rules match, the decision is the strictest (DECLINE > HOLD > APPROVE) and `reason_codes` follow evaluation order.

### Concurrency and isolation
Every `session_id` has its own state and its own lock; nights never share anything. Run **one** worker: state lives in memory.

## Run locally

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...        # or OPENAI_API_KEY / ANTHROPIC_API_KEY
python run.py            # listens on $PORT (default 8000)
```

Environment variables:

| Variable | Meaning |
|---|---|
| `GEMINI_API_KEY` / `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | key of the LLM used to compile rules (one is enough) |
| `LLM_PROVIDER` | `gemini`, `openai` or `anthropic` (default: whichever key is set) |
| `LLM_MODEL` | model name; for Gemini a comma-separated list tried in order when one is busy (default `gemini-flash-latest,gemini-2.5-flash,gemini-flash-lite-latest,gemini-2.5-flash-lite,gemini-2.0-flash`) |
| `COMPILE_TIMEOUT` | seconds allowed to compile one ruleset (default 6) |

## Tests

```bash
python -m tests.replay tests/night0.json                         # Night 0, rules seeded from tests/known_rules.json
python -m tests.replay tests/night0.json --url https://<your-app>  # Night 0 against the deployed service (uses the real LLM)
python -m tests.test_scenarios                                   # ledger, holds, verdicts, ordering, validation
```

## Deploy (Railway / Render / Koyeb)
Start command: `python run.py` (reads `$PORT`; also in `Procfile` and `Dockerfile`). Set one LLM key as an environment variable. Keep the service awake for the whole 48-hour evaluation window (a pinger on `/health` every 5 minutes if the host sleeps).

## Tech stack
Python 3.12, FastAPI, Uvicorn, httpx, an LLM API (Gemini / OpenAI / Anthropic) for rule compilation.

## AI tools used
- **Rule compilation at runtime:** an LLM API (Gemini, OpenAI or Anthropic, chosen by environment variable).
- **AI coding assistant:** Claude (Anthropic) was used to help write and test this code, as allowed by the rulebook (section 4.1).

## Credits
Open-source libraries: FastAPI, Uvicorn, httpx (see `requirements.txt`).
