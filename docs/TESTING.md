# Testing

## Scenario tests: `python -m tests.test_scenarios`

19 tests run the app in-process with seeded rules (no LLM needed):

- validation errors: malformed JSON, missing and invalid fields, unknown type, session and account
- duplicate delivery returns the stored answer; a changed payload gets `PAYLOAD_MISMATCH`
- out-of-order waves are put back in order; a lost event is given up after `gap_timeout_ms`, and its late copy gets `STALE_SEQ`
- insufficient funds and frozen accounts
- HOLD reserves money; hold capacity per Dhaka hour turns extra HOLDs into APPROVE
- `ANALYST_VERDICT` FRAUD releases the hold and marks the payee; LEGIT captures it
- INTERNAL transfers credit the receiving account

Result: **19 passed, 0 failed**.

## Night 0 replay: `python -m tests.replay tests/night0.json [--url URL]`

Replays the sample night, including the out-of-order wave (seq 4 before seq 3), and compares every answer with the expected one.

| Run | Result |
|---|---|
| Local, rules seeded from `known_rules.json` | 7 / 7 |
| Live Render service, warm | every answer matches; `RULES_UPDATE` with 2 English rules compiled in about 1.4 s; the TRANSFER is held as `R-ATO-03 / ACCOUNT_TAKEOVER` with all facts equal |

## LLM checks

- `/debug/compile` on the R-ATO-03 text returns exactly the official compiled JSON.
- Mocked tests: model fallback on 503/429, hedging when the first model hangs (answer in about 3.5 s), one batch request for 5 rules, and the slow-LLM path (`422` at 7 s, then the late install makes the next TRANSFER a HOLD).
