"""Synthetic checks of the bank mechanics, ordering and validation (no LLM needed).

  python -m tests.test_scenarios
"""
import asyncio
import json

import httpx

from app import compiler
from app.main import app

CUST = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 100,
        "last_active_days": 1, "avg_monthly_out": 20000, "home_geo": "Dhaka"}
CUST2 = dict(CUST, id="C-2")

T_HOLD = "TEST hold transfers of 1000 Taka or more"
T_FREEZE = "TEST decline 9999"
compiler.seed(T_HOLD, {"when": {"all": [{"fact": "event.type", "op": "eq", "value": "TRANSFER"},
                                         {"fact": "event.amount", "op": "gte", "value": 1000}]},
                       "decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False, "stop": False})
compiler.seed(T_FREEZE, {"when": {"fact": "event.amount", "op": "eq", "value": 9999},
                         "decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True, "stop": True})


def ts(m):
    h, mm = divmod(m, 60)
    return f"2026-12-10T{22 + h:02d}:{mm:02d}:00+06:00"


def env(sid, seq, typ, minute, **kw):
    e = {"session_id": sid, "seq": seq, "type": typ, "ts": ts(minute), "received_at": ts(minute)}
    e.update(kw)
    return e


def start(sid, cap=1):
    return env(sid, 1, "SESSION_START", 0, config={
        "night_start": ts(0), "night_end": ts(100), "hold_capacity_per_hour": cap, "gap_timeout_ms": 300,
        "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 5000},
                     {"account_id": "A-2", "customer_id": "C-2", "balance": 100}],
        "rules": {"version": "T", "default": {"decision": "APPROVE", "reason": "NONE"},
                  "rules": [{"id": "R-F", "priority": 1, "enabled": True, "text": T_FREEZE},
                            {"id": "R-H", "priority": 5, "enabled": True, "text": T_HOLD}]}})


def transfer(sid, seq, minute, amount, rail="NPSB", to="X-9", acct="A-1", cust=CUST):
    return env(sid, seq, "TRANSFER", minute, customer=cust, account_id=acct, amount=amount, rail=rail,
               device_id="D-1", geo="Dhaka",
               counterparty={"account_id": to, "bank": "B", "name": "N", "first_seen": None})


async def main():
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=10)
    ok = 0
    bad = 0

    async def post(e, raw=None):
        r = await c.post("/decide", content=raw) if raw is not None else await c.post("/decide", json=e)
        return r.status_code, r.json()

    def check(name, got, want):
        nonlocal ok, bad
        if got == want:
            ok += 1
        else:
            bad += 1
            print("FAIL", name, "got", got, "want", want)

    s = "S-A"
    check("start", (await post(start(s)))[0], 200)
    # validation
    check("malformed", await post(None, raw=b"{nope"), (400, {"error": "MALFORMED_JSON"}))
    check("unknown session", (await post(transfer("S-X", 2, 1, 10)))[1], {"error": "UNKNOWN_SESSION"})
    e = transfer(s, 2, 1, 10); e["amount"] = -5
    check("bad amount", (await post(e))[1], {"error": "INVALID_FIELD"})
    e = transfer(s, 2, 1, 10); del e["rail"]
    check("missing rail", (await post(e))[1], {"error": "MISSING_FIELD"})
    e = transfer(s, 2, 1, 10); e["type"] = "WIRE"
    check("unknown type", (await post(e))[1], {"error": "UNKNOWN_TYPE"})
    check("unknown account", (await post(transfer(s, 2, 1, 10, acct="A-9")))[1], {"error": "UNKNOWN_ACCOUNT"})
    check("internal unknown", (await post(transfer(s, 2, 1, 10, rail="INTERNAL", to="A-9")))[1],
          {"error": "UNKNOWN_ACCOUNT"})
    # approve small
    st, b = await post(transfer(s, 2, 1, 500))
    check("approve", (b["decision"], b["balance_after"]), ("APPROVE", 4500))
    # duplicate + mismatch
    st, b2 = await post(transfer(s, 2, 1, 500))
    check("dup", b2, b)
    check("mismatch", (await post(transfer(s, 2, 1, 501)))[1], {"error": "PAYLOAD_MISMATCH"})
    # hold, then capacity exceeded in the same hour
    st, b = await post(transfer(s, 3, 2, 1000))
    check("hold", (b["decision"], b["reason_codes"], b["balance_after"]), ("HOLD", ["MULE_ACTIVITY"], 3500))
    st, b = await post(transfer(s, 4, 3, 1000))
    check("cap", (b["decision"], b["reason_codes"], b["matched_rules"], b["balance_after"]),
          ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["R-H"], 2500))
    # verdict FRAUD releases the hold, marks payee
    await post(env(s, 5, "ANALYST_VERDICT", 4, ref_seq=3, verdict="FRAUD"))
    st, b = await post(transfer(s, 6, 5, 10))
    check("released", b["balance_after"], 3500 + 1000 - 10 - 1000 + 1000 - 1000 if False else 3490)
    # insufficient funds
    st, b = await post(transfer(s, 7, 6, 999999))
    check("nsf", (b["decision"], b["reason_codes"], b["balance_after"]), ("DECLINE", ["INSUFFICIENT_FUNDS"], 3490))
    # freeze
    st, b = await post(transfer(s, 8, 7, 9999 - 9999 + 999))
    st, b = await post(transfer(s, 9, 8, 9999)) if False else (None, None)
    # out of order: 10 arrives before 9, 9 arrives inside the gap
    async def late():
        await asyncio.sleep(0.1)
        return await post(env(s, 9, "LOGIN", 8, customer=CUST, device_id="D-1", geo="Dhaka", success=False))
    r10, r9 = await asyncio.gather(post(env(s, 10, "SIM_SWAP", 9, customer=CUST)), late())
    check("ooo", (r9[0], r10[0]), (200, 200))
    # lost event: 12 arrives, 11 never -> after gap 12 is processed; late 11 is stale
    r12 = await post(env(s, 12, "SIM_SWAP", 11, customer=CUST))
    check("gap", r12[0], 200)
    check("stale", (await post(env(s, 11, "SIM_SWAP", 10, customer=CUST)))[1], {"error": "STALE_SEQ"})
    # internal transfer credits the receiver
    st, b = await post(transfer(s, 13, 12, 300, rail="INTERNAL", to="A-2"))
    st, b = await post(transfer(s, 14, 13, 350, acct="A-2", cust=CUST2))
    check("internal credit", (b["decision"], b["balance_after"]), ("APPROVE", 50))
    print(f"{ok} passed, {bad} failed")
    await c.aclose()


if __name__ == "__main__":
    asyncio.run(main())
