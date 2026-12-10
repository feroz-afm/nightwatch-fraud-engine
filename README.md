<div align="center">

# 🌙 Night Watch

### A real-time fraud rule engine for Byte City Bank, with an LLM that turns the risk desk's spoken-English rules into exact rules, live

**Byte City AI Hackathon · RUET CSE Fest 2K27 · Mission 01 (online preliminary)**

**Team Epoch Zero**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![Gemini](https://img.shields.io/badge/LLM-Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Render](https://img.shields.io/badge/Hosted_on-Render-46E3B7?logo=render&logoColor=black)
![Tests](https://img.shields.io/badge/tests-19%2F19_scenarios_·_7%2F7_Night_0-brightgreen)

**Live service:** https://nightwatch-fraud-engine.onrender.com

</div>

---

Night Watch is one HTTP service. It takes in the events of many simulated banking nights at the same time and keeps each night's bank state: balances, holds, freezes and history. It turns the risk desk's **plain-English fraud rules** into exact JSON rules with an LLM, and returns the one correct decision for every event within the 8-second limit.

## 📑 Contents

1. [Highlights](#-highlights)
2. [API](#-api)
3. [Architecture](#-architecture)
4. [The request pipeline](#-the-request-pipeline)
5. [The AI part: compiling the desk's English](#-the-ai-part-compiling-the-desks-english)
6. [Making the LLM safe for a live bank](#-making-the-llm-safe-for-a-live-bank)
7. [Facts and features](#-facts-and-features)
8. [Rule engine](#-rule-engine)
9. [Ledger, holds and analyst verdicts](#-ledger-holds-and-analyst-verdicts)
10. [Validation and errors](#-validation-and-errors)
11. [Project structure](#-project-structure)
12. [Run locally](#-run-locally)
13. [Configuration](#-configuration)
14. [Tests](#-tests)
15. [Deployment](#-deployment)
16. [Team](#-team)
17. [AI tools used](#-ai-tools-used)

## ✨ Highlights

| | Feature | What it means |
|---|---|---|
| 🧠 | **LLM rule compiler** | Each English rule text is translated by Gemini into the exact JSON rule (`when` / `then` / `stop`), checked structurally, and cached by hash. |
| ⚡ | **Never late** | Compiling starts the moment a ruleset arrives. Slow models are hedged by a second model, and the answer always comes inside the time limit. |
| 🔁 | **Model fallback** | When a model is busy (429/503) or missing (404), the next one in the list is tried, and the busy model is skipped for 60 s. |
| 📬 | **Exactly-once, in order** | Duplicates get the stored answer, changed payloads get `409 PAYLOAD_MISMATCH`, and out-of-order events wait in a per-night queue. |
| 💰 | **A real ledger** | Balances, holds, freezes, hourly hold capacity, analyst verdicts, INTERNAL credits and confirmed fraudsters are all tracked per night. |
| 📊 | **51 features** | Every built-in fact and every feature of the keyword table: counts, sums, maxima, distinct counts and "minutes since". |
| 🧱 | **Isolated nights** | Every `session_id` has its own state and lock, so many nights run at once without sharing anything. |
| ✅ | **Tested** | 19 scenario tests plus a replay of Night 0, both locally and against the live service. |

## 🔌 API

| Method | Path | What it does |
|---|---|---|
| `GET` / `HEAD` | `/health` | `{"status":"ok"}` (used by the uptime monitor) |
| `GET` / `HEAD` | `/` | `{"service":"night-watch","status":"ok"}` |
| `POST` | `/decide` | One event in, one decision out |
| `GET` / `POST` | `/debug/compile?text=...` | Shows how one English rule is compiled (provider, seconds, JSON) |

**Example: a transfer that a rule holds**

```http
POST /decide
Content-Type: application/json

{"session_id":"S-014","seq":6,"type":"TRANSFER","ts":"2026-12-10T22:41:00+06:00",
 "account_id":"A-113","amount":15000, "...": "..."}
```

```json
{
  "decision": "HOLD",
  "reason_codes": ["ACCOUNT_TAKEOVER"],
  "matched_rules": ["R-ATO-03"],
  "actions": [],
  "facts": {"f.mins_since_sim_swap": 12, "counterparty.is_new": true}
}
```

Every non-money event (`LOGIN`, `SIM_SWAP`, `DEVICE_CHANGE`, `RULES_UPDATE`, …) is answered with `ACK` and kept in the night's history, so later features can read it. A DECLINE that freezes the account carries `"actions": [{"type": "FREEZE", "account_id": "..."}]`. Errors come back as `{"error": "<CODE>"}` with the right HTTP status.

## 🏗️ Architecture

```mermaid
flowchart LR
    G[Grader / bank events] -->|POST /decide| V[Validate]
    V --> I[Idempotency<br/>stored answers]
    I --> Q[Per-session<br/>ordering queue]
    Q --> P[Process in seq order]
    P --> L[(Night state<br/>balances · holds · freezes · history)]
    P --> E[Rule engine]
    E --> F[Facts & features]
    R[RULES_UPDATE /<br/>SESSION_START] -->|English rules| C[LLM rule compiler]
    C -->|Gemini API| LLM[(Gemini models)]
    C -->|exact JSON rules| E
    C <--> K[(Cache by<br/>sha256 of text)]
```

- **One process, one worker.** All state lives in memory, so the service runs a single Uvicorn worker (`run.py`).
- **One state per night.** A `Session` object holds the accounts, available balances, open holds, frozen accounts, confirmed fraud payees, hold counts per hour, the compiled ruleset, the processed history and every stored answer.
- **Async everywhere.** FastAPI + asyncio. Each session has its own `asyncio.Lock`, so one slow night never blocks another.

## 🔄 The request pipeline

```
POST /decide
   │
   ├─ 1. validate        → 400 MALFORMED_JSON / MISSING_FIELD / INVALID_FIELD / UNKNOWN_TYPE / UNKNOWN_SESSION / UNKNOWN_ACCOUNT
   ├─ 2. idempotency     → same seq + same payload: the stored answer · different payload: 409 PAYLOAD_MISMATCH
   ├─ 3. ordering        → per-session queue by seq; a hole waits gap_timeout_ms, then is given up (late copy: 409 STALE_SEQ)
   └─ 4. process in seq order
          SESSION_START / RULES_UPDATE → compile every enabled rule text (cached, in parallel) → ACK or 422
          money in        → credit, APPROVE
          money out       → frozen? → funds? → rule engine → hold capacity → freeze → apply & store
          ANALYST_VERDICT → release / capture the hold, mark the payee as a confirmed fraudster
          other events    → ACK (kept in the night's history for features)
```

**Idempotency.** The payload key is the event without `received_at`, serialized with sorted keys. A retry of the same event gets exactly the same status and body back.

**Ordering.** Events are processed strictly by `seq`. If `seq 4` arrives before `seq 3`, it waits. A gap timer of `gap_timeout_ms` starts; if the hole is still open when it fires, the missing seq is given up and the queue moves on. If the missing event shows up later, it gets `409 STALE_SEQ`.

**Time budget.** A request never waits more than 7.6 s; the grader's limit is 8 s.

## 🧠 The AI part: compiling the desk's English

The risk desk writes rules like this:

> *"If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules."*

`app/compiler.py` sends each rule text to the LLM with a system prompt (`app/prompt.py`) that contains:

- the full keyword table (every built-in fact and feature, with its meaning),
- the operators (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `contains_any`, `is_missing`),
- the allowed decisions, reason codes and enum values,
- the desk's speaking conventions ("or less" → `lte`, "never paid before" → `counterparty.is_new`, …),
- two worked examples.

The model answers with strict JSON at temperature 0:

```json
{ "when": { "all": [
    { "fact": "f.mins_since_sim_swap", "op": "lte", "value": 60 },
    { "fact": "counterparty.is_new",   "op": "eq",  "value": true },
    { "any": [
      { "fact": "event.amount",      "op": "gte", "value": 50000 },
      { "fact": "f.out_count_10m",   "op": "gte", "value": 1 } ] } ] },
  "then": { "decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true },
  "stop": true }
```

This is exactly the official compiled answer for that rule.

## 🛡️ Making the LLM safe for a live bank

An LLM is slow, sometimes busy, and sometimes wrong. A bank cannot wait. This is how Night Watch deals with it:

| Problem | What Night Watch does |
|---|---|
| A wrong or broken answer | Every compiled rule is **checked structurally** (known facts, valid operators, value types, decisions, reasons). A bad answer is retried. |
| The same text again | Answers are **cached by the sha256 of the text**, in memory and on disk, so a text is translated once. |
| Rules arrive late in the queue | Compiling **starts the moment the ruleset arrives**, before its turn in the queue. |
| Several rules at once | Rules are compiled **in one batch request** (5 s cap), with a **per-rule parallel** fallback. |
| A slow model | After 2.5 s a **second model is asked in parallel (hedging)**. The first good answer wins. |
| A busy or missing model | **Model fallback** on 404 / 429 / 500 / 503. A busy model is skipped for 60 s. |
| The LLM is still not done | The service answers within 7 s. The ruleset is **installed in the background** as soon as it is ready and used for the rest of the night. |
| A cold start | On start-up the service **warms the LLM connection**, so the first real request is fast. |

Default Gemini model order: `gemini-2.5-flash-lite`, `gemini-flash-lite-latest`, `gemini-2.0-flash`, `gemini-2.5-flash`, `gemini-flash-latest`.

## 📊 Facts and features

`app/features.py` implements **every built-in fact and all 51 features** of the keyword table. Each feature knows its:

- **event types** (for example `TRANSFER`, `MFS_CASHOUT`, `CARD_TXN`, `BILL_PAY`),
- **shared key** (`account_id`, `customer_id`, `card_id`, `counterparty.account_id`, …),
- **window** in minutes, with **both ends included**,
- whether the **current event counts**.

```python
"f.out_count_10m":       f_count(OUT_TYPES, "account_id", 10)
"f.cp_senders_30m":      f_distinct(("TRANSFER",), "counterparty.account_id", 30, include_current=True)
"f.card_max_120m":       f_max(("CARD_TXN",), "card_id", 120, include_current=True)
"f.mins_since_sim_swap": f_mins_since(("SIM_SWAP",), "customer_id")
```

**Missing facts follow the language exactly:** every operator except `is_missing` is false on a missing fact, and booleans are never treated as numbers.

## ⚙️ Rule engine

`app/rules.py`:

1. Rules run by `priority`, ties broken by `id`.
2. Disabled rules are skipped.
3. A matching rule with `stop: true` ends evaluation.
4. When several rules match, the **strictest decision wins** (`DECLINE` > `HOLD` > `APPROVE`). `reason_codes` follow evaluation order, without duplicates, and `NONE` is dropped unless nothing else is left.
5. `freeze` happens only when the final decision is `DECLINE` and a matching DECLINE rule asks for it.
6. `facts` reports every built-in fact and feature that an enabled rule reads (`null` when missing).
7. If nothing matches, the ruleset's `default` decision is used.

> **Assumption:** the specification does not say how several matching non-stop rules combine. We chose "strictest decision wins", the safe choice for a bank.

## 💰 Ledger, holds and analyst verdicts

For every money-out event (`TRANSFER`, `MFS_CASHOUT`, `CARD_TXN`, `BILL_PAY`) the steps are:

```
frozen account?          → DECLINE ACCOUNT_FROZEN
not enough available?    → DECLINE INSUFFICIENT_FUNDS
rule engine              → APPROVE / HOLD / DECLINE (+ freeze)
HOLD over the hour limit → APPROVE (hold_capacity_per_hour, Dhaka clock hour)
freeze                   → the account is frozen for the rest of the night
apply                    → APPROVE debits · HOLD reserves the amount · DECLINE changes nothing
```

- **Money in** (`SALARY_CREDIT`, `REMITTANCE_IN`) credits the account and is approved.
- **INTERNAL** transfers that go through credit the receiving account in the same bank.
- **`ANALYST_VERDICT`**
  - `FRAUD` releases the hold (the money goes back) and marks the payee as a **confirmed fraudster** for every later transfer.
  - `LEGIT` captures the hold (the money leaves) and credits the receiver when it is INTERNAL.

## 🚦 Validation and errors

| Status | Code | When |
|---|---|---|
| 400 | `MALFORMED_JSON` | The body is not a JSON object |
| 400 | `MISSING_FIELD` | A required field of that event type is missing |
| 400 | `INVALID_FIELD` | Wrong type, bad timestamp (`+06:00` required), bad enum, negative amount, … |
| 400 | `UNKNOWN_TYPE` | Event type not in the specification |
| 400 | `UNKNOWN_SESSION` | An event for a night that never started |
| 400 | `UNKNOWN_ACCOUNT` | An account that is not in the night's config |
| 409 | `PAYLOAD_MISMATCH` | Same `seq`, different payload |
| 409 | `STALE_SEQ` | The `seq` was already given up after its gap timeout |
| 422 | `COMPILATION_FAILED` | A ruleset could not be compiled in time (it is still installed in the background when ready) |

Validation lives in `app/validate.py`, with one field table per event type.

## 📁 Project structure

```
nightwatch-fraud-engine/
├── app/
│   ├── main.py        # FastAPI app, sessions, idempotency, ordering queue, ledger, verdicts
│   ├── compiler.py    # LLM rule compiler: providers, fallback, hedging, batching, cache
│   ├── prompt.py      # system prompt: keyword table, operators, conventions, examples
│   ├── features.py    # built-in facts and the 51 features
│   ├── rules.py       # rule checking and evaluation, combining matched rules
│   ├── validate.py    # request validation per event type
│   └── timeutil.py    # Asia/Dhaka timestamps and hour buckets
├── tests/
│   ├── replay.py          # replays a night (locally or against a URL)
│   ├── test_scenarios.py  # 19 scenario tests
│   ├── night0.json        # Night 0 sample
│   └── known_rules.json   # official compiled rules, for offline replay
├── docs/              # architecture notes, testing notes, team photos
├── run.py             # starts Uvicorn on $PORT, one worker
├── Dockerfile
├── Procfile
└── requirements.txt
```

## 💻 Run locally

```bash
git clone https://github.com/feroz-afm/nightwatch-fraud-engine.git
cd nightwatch-fraud-engine
pip install -r requirements.txt
export GEMINI_API_KEY=...        # or OPENAI_API_KEY / ANTHROPIC_API_KEY
python run.py                    # listens on $PORT (default 8000)
curl http://localhost:8000/health
```

Or with Docker:

```bash
docker build -t nightwatch .
docker run -p 8000:8000 -e GEMINI_API_KEY=... nightwatch
```

## 🔧 Configuration

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` / `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | — | Key of the LLM used to compile rules (one is enough) |
| `LLM_PROVIDER` | whichever key is set | `gemini`, `openai` or `anthropic` |
| `LLM_MODEL` | see [above](#-making-the-llm-safe-for-a-live-bank) | Model name; for Gemini a comma-separated list tried in order |
| `HEDGE_AFTER` | `2.5` | Seconds before a second model is asked in parallel |
| `BATCH_COMPILE` | `1` | Compile a whole ruleset in one request (`0` = one request per rule) |
| `COMPILE_TIMEOUT` | `25` | Background limit for one ruleset; requests still answer within ~7 s |
| `COMPILE_CACHE` | `compile_cache.json` | File for the compile cache |
| `PORT` | `8000` | Port to listen on |

The API key is only ever read from the environment. It is never in the code or in this repository.

## ✅ Tests

```bash
python -m tests.test_scenarios                                  # 19 scenario tests
python -m tests.replay tests/night0.json                        # Night 0, rules seeded from known_rules.json
python -m tests.replay tests/night0.json --url https://nightwatch-fraud-engine.onrender.com   # against the live service
```

| Suite | Result |
|---|---|
| Scenario tests (validation, duplicates, payload mismatch, holds and hour capacity, analyst verdicts, insufficient funds, INTERNAL transfers, out-of-order waves, lost events) | **19 / 19** |
| Night 0 replay, local | **7 / 7** |
| Night 0 replay, live service (warm) | every answer matches; the 2 English rules compile in about 1.4 s |
| Rule R-ATO-03 through `/debug/compile` | identical to the official compiled JSON |

Mock tests also covered: model fallback, hedging when the first model hangs, batch compile (one request for 5 rules) and the slow-LLM path (answer at 7 s, then late install).

More detail: [docs/TESTING.md](docs/TESTING.md).

## 🚀 Deployment

- **Host:** [Render](https://render.com) web service (Docker, free tier), at https://nightwatch-fraud-engine.onrender.com
- **Start command:** `python run.py` (reads `$PORT`; also in `Procfile` and `Dockerfile`)
- **Secret:** `GEMINI_API_KEY` set as a Render environment variable
- **Always awake:** an [UptimeRobot](https://uptimerobot.com) monitor pings `/health` every 5 minutes for the whole 48-hour evaluation window, so the free instance never sleeps

## 👥 Team

**Team Epoch Zero** · Pundra University of Science & Technology and East West University

<table>
  <tr>
    <td align="center" width="200">
      <img src="docs/team/md-feroz-ahmed.jpg" width="140" alt="Md Feroz Ahmed"/><br/>
      <b>Md Feroz Ahmed</b><br/>
      Team Leader · Lead Developer<br/>
      <sub>Server architecture, LLM rule compiler, deployment, testing</sub><br/>
      <sub>Pundra University</sub><br/>
      <a href="https://github.com/feroz-afm">@feroz-afm</a>
    </td>
    <td align="center" width="200">
      <img src="docs/team/md-naim-babu.jpg" width="140" alt="Md. Naim Babu"/><br/>
      <b>Md. Naim Babu</b><br/>
      Backend Developer<br/>
      <sub>API, validation, ledger, holds and verdicts</sub><br/>
      <sub>Pundra University</sub>
    </td>
    <td align="center" width="200">
      <img src="docs/team/md-toufic-hasan.jpg" width="140" alt="Md Toufic Hasan"/><br/>
      <b>Md Toufic Hasan</b><br/>
      Video &amp; Presentation<br/>
      <sub>Explanation video and presentation</sub><br/>
      <sub>Pundra University</sub>
    </td>
    <td align="center" width="200">
      <img src="docs/team/md-rakibul-hasan.jpg" width="140" alt="Md. Rakibul Hasan"/><br/>
      <b>Md. Rakibul Hasan</b><br/>
      Feature Engineer<br/>
      <sub>Facts and the 51 features</sub><br/>
      <sub>East West University</sub>
    </td>
  </tr>
</table>

## 🤖 AI tools used

- **Rule compilation at runtime:** the Google Gemini API (OpenAI or Anthropic can be chosen by environment variable instead).
- **AI assistants used while building:** Claude (Anthropic), ChatGPT (OpenAI) and Gemini (Google) helped with writing, testing and documenting the code, as allowed by the rulebook (section 4.1).

## 🙏 Credits

Open-source libraries: [FastAPI](https://fastapi.tiangolo.com), [Uvicorn](https://www.uvicorn.org), [httpx](https://www.python-httpx.org) (see `requirements.txt`).

<div align="center">

Made with ☕ at night by **Team Epoch Zero** · RUET CSE Fest 2K27

</div>
