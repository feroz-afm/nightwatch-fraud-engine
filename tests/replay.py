"""Replay a Night file (like Night_Watch_Night_0.json) against the service and compare answers.

  python -m tests.replay night.json                 # in-process, rules seeded from tests/known_rules.json
  python -m tests.replay night.json --url https://your-app.example.com   # against a deployed service

Deliveries are sent in file order; consecutive deliveries of an out-of-order wave ("ooo") are sent
concurrently with a small stagger, like the grader does.
"""
import argparse
import asyncio
import json
import sys
import time

import httpx

GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after")


def compare(exp_status, exp_body, status, body):
    problems = []
    if status != exp_status:
        problems.append(f"status {status} != {exp_status}")
    if exp_status != 200:
        if body.get("error") != exp_body.get("error"):
            problems.append(f"error {body.get('error')} != {exp_body.get('error')}")
        return problems
    for k in GRADED:
        if k in exp_body and body.get(k) != exp_body[k]:
            problems.append(f"{k}: {body.get(k)!r} != {exp_body[k]!r}")
    for fk, fv in (exp_body.get("facts") or {}).items():
        got = (body.get("facts") or {}).get(fk, "<absent>")
        if got != fv or type(got) is not type(fv):
            problems.append(f"facts[{fk}]: {got!r} != {fv!r}")
    return problems


async def run(path, url):
    night = json.load(open(path))
    if url:
        client = httpx.AsyncClient(base_url=url, timeout=10)
    else:
        from app import compiler
        from app.main import app
        for text, comp in json.load(open("tests/known_rules.json")).items():
            compiler.seed(text, comp)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", timeout=10)

    dels = night["deliveries"]
    groups, i = [], 0
    while i < len(dels):
        if dels[i]["wave"] == "ooo":
            j = i
            while j < len(dels) and dels[j]["wave"] == "ooo" and dels[j].get("block") == dels[i].get("block"):
                j += 1
            groups.append(dels[i:j]); i = j
        else:
            groups.append([dels[i]]); i += 1

    # an "ooo" wave lists its order in night["waves"]
    wave_orders = [w["order"] for w in night.get("waves", [])]
    fails = 0
    async def send(d, delay):
        await asyncio.sleep(delay)
        t0 = time.monotonic()
        r = await client.post("/decide", json=d["event"])
        return d, r.status_code, r.json(), time.monotonic() - t0

    wi = 0
    for g in groups:
        if len(g) > 1 or g[0]["wave"] == "ooo":
            order = wave_orders[wi] if wi < len(wave_orders) else [d["event"]["seq"] for d in g]
            wi += 1
            by_seq = {d["event"]["seq"]: d for d in g}
            tasks = [send(by_seq[sq], k * 0.05) for k, sq in enumerate(order)]
            results = await asyncio.gather(*tasks)
        else:
            results = [await send(g[0], 0)]
        for d, st, body, dt in results:
            p = compare(d["status"], d["body"], st, body)
            mark = "OK " if not p else "BAD"
            if p:
                fails += 1
            print(f"{mark} seq={d['event']['seq']:>3} {d['event']['type']:<15} {st} {dt*1000:6.0f}ms "
                  f"{body.get('decision', body.get('error'))} {'; '.join(p)}")
    print(f"\n{len(dels) - fails}/{len(dels)} deliveries match")
    await client.aclose()
    return fails


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("night")
    ap.add_argument("--url")
    a = ap.parse_args()
    sys.exit(1 if asyncio.run(run(a.night, a.url)) else 0)
