"""Turns the desk's English rule texts into exact rules with an LLM.

Provider is chosen by environment variables:
  LLM_PROVIDER = gemini | openai | anthropic   (default: whichever key is set)
  GEMINI_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY
  LLM_MODEL    = model name (optional; sensible default per provider)
Every compiled text is cached in memory and on disk, so the same text is never sent twice.
"""
import asyncio
import hashlib
import json
import os
import re
import time

import httpx

from .prompt import SYSTEM_PROMPT
from .rules import check_compiled

CACHE_FILE = os.environ.get("COMPILE_CACHE", "compile_cache.json")
COMPILE_TIMEOUT = float(os.environ.get("COMPILE_TIMEOUT", "25.0"))  # background limit; requests wait at most ~7 s

_cache = {}
_inflight = {}
try:
    with open(CACHE_FILE) as fh:
        _cache = json.load(fh)
except Exception:
    _cache = {}

_client = None
_gemini_down = {}


def _http():
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(COMPILE_TIMEOUT + 1))
    return _client


def _provider():
    p = os.environ.get("LLM_PROVIDER", "").lower()
    if p:
        return p
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "none"


class LLMError(RuntimeError):
    pass


def _check(r):
    if r.status_code >= 400:
        raise LLMError(f"LLM HTTP {r.status_code}: {r.text[:400]}")


def gemini_models():
    return [m.strip() for m in os.environ.get(
        "LLM_MODEL", "gemini-2.5-flash-lite,gemini-flash-lite-latest,gemini-2.0-flash,gemini-2.5-flash,gemini-flash-latest"
    ).split(",") if m.strip()]


def _extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    return json.loads(text[start:end + 1])


async def _call_llm(rule_text, user=None, models=None):
    prov = _provider()
    if user is None:
        user = "Text: " + json.dumps(rule_text, ensure_ascii=False) + "\nAnswer:"
    c = _http()
    if prov == "gemini":
        models = models or gemini_models()
        key = os.environ["GEMINI_API_KEY"].strip()
        last = None
        errors = []
        for model in models:
            if model in _gemini_down and time.monotonic() - _gemini_down[model] < 60:
                continue
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            gen = {"temperature": 0, "responseMimeType": "application/json"}
            body = {
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": dict(gen, thinkingConfig={"thinkingBudget": 0}),
            }
            hdr = {"x-goog-api-key": key}
            r = await c.post(url, headers=hdr, json=body)
            if r.status_code in (401, 403):  # some key formats are only accepted as a query parameter
                r = await c.post(url, params={"key": key}, json=body)
                hdr = None
            if r.status_code == 400:  # model does not accept a thinking budget: ask again without it
                body["generationConfig"] = gen
                r = await (c.post(url, headers=hdr, json=body) if hdr else c.post(url, params={"key": key}, json=body))
            if r.status_code in (404, 429, 500, 503):  # busy, rate-limited or unknown model: try the next one
                _gemini_down[model] = time.monotonic()
                last = f"{model}: HTTP {r.status_code} {r.text[:160]}"
                errors.append(last)
                continue
            _check(r)
            data = r.json()
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts if not p.get("thought"))
        _gemini_down.clear()
        raise LLMError("all Gemini models failed: " + " | ".join(errors or [str(last)]))
    if prov == "openai":
        model = os.environ.get("LLM_MODEL", "gpt-4.1-mini")
        r = await c.post("https://api.openai.com/v1/chat/completions",
                         headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"].strip()},
                         json={"model": model, "temperature": 0,
                               "response_format": {"type": "json_object"},
                               "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                                            {"role": "user", "content": user}]})
        _check(r)
        return r.json()["choices"][0]["message"]["content"]
    if prov == "anthropic":
        model = os.environ.get("LLM_MODEL", "claude-sonnet-5-5")
        r = await c.post("https://api.anthropic.com/v1/messages",
                         headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"].strip(),
                                  "anthropic-version": "2023-06-01"},
                         json={"model": model, "max_tokens": 6000, "temperature": 0,
                               "system": SYSTEM_PROMPT,
                               "messages": [{"role": "user", "content": user}]})
        _check(r)
        return "".join(b.get("text", "") for b in r.json()["content"])
    raise RuntimeError("no LLM configured")


def _normalise(obj):
    then = {"decision": obj.get("decision"), "reason": obj.get("reason"),
            "freeze": bool(obj.get("freeze", False))}
    if "then" in obj and isinstance(obj["then"], dict):
        then = {"decision": obj["then"].get("decision"), "reason": obj["then"].get("reason"),
                "freeze": bool(obj["then"].get("freeze", False))}
    if then["decision"] != "DECLINE":
        then["freeze"] = False
    out = {"when": obj.get("when"), "then": then, "stop": obj.get("stop")}
    check_compiled(out)
    return out


def _save():
    try:
        tmp = CACHE_FILE + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(_cache, fh, ensure_ascii=False)
        os.replace(tmp, CACHE_FILE)
    except Exception:
        pass


async def _attempt(text, models=None):
    raw = await _call_llm(text, models=models)
    return _normalise(_extract_json(raw))


HEDGE_AFTER = float(os.environ.get("HEDGE_AFTER", "2.5"))


async def _compile_text_uncached(text, deadline):
    """Ask the LLM; if it has not answered after HEDGE_AFTER seconds, also ask a second model and
    take whichever valid answer comes first. Retries until the deadline."""
    last = None
    while deadline - time.monotonic() > 0.8:
        tasks = [asyncio.ensure_future(_attempt(text))]
        alt = None
        if _provider() == "gemini":
            ms = gemini_models()
            alt = ms[1:] + ms[:1] if len(ms) > 1 else None
        try:
            pending = set(tasks)
            hedged = False
            while pending:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                wait_for = min(remaining, HEDGE_AFTER) if not hedged else remaining
                done, pending = await asyncio.wait(pending, timeout=wait_for, return_when=asyncio.FIRST_COMPLETED)
                for d in done:
                    if d.exception() is None:
                        for p in pending:
                            p.cancel()
                        return d.result()
                    last = d.exception()
                if not hedged and alt is not None:
                    hedged = True
                    pending.add(asyncio.ensure_future(_attempt(text, models=alt)))
                elif not done and hedged:
                    continue
            for p in pending:
                p.cancel()
        except Exception as e:  # noqa: BLE001
            last = e
        await asyncio.sleep(0.4)  # do not hammer a rate-limited API
    raise RuntimeError(f"compile failed: {last!r}")


def _key(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def compile_text(text, deadline=None):
    k = _key(text)
    if k in _cache:
        return _cache[k]
    if deadline is None:
        deadline = time.monotonic() + COMPILE_TIMEOUT
    if k not in _inflight:
        _inflight[k] = asyncio.ensure_future(_compile_text_uncached(text, deadline))
    task = _inflight[k]
    try:
        res = await asyncio.shield(task)
    except Exception:
        _inflight.pop(k, None)
        raise
    _cache[k] = res
    _inflight.pop(k, None)
    _save()
    return res


_prewarmed = {}


def prewarm(ruleset):
    """Start compiling a ruleset as soon as it arrives (before its turn in the queue)."""
    try:
        sig = json.dumps(ruleset, sort_keys=True)
        if sig not in _prewarmed:
            _prewarmed[sig] = asyncio.ensure_future(_compile_ruleset(ruleset))
            _prewarmed[sig].add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
    except Exception:
        pass


async def _compile_batch(texts, deadline):
    """One LLM request for several texts (saves rate limit). Fills the cache."""
    user = ("Translate each of these rule texts separately, following all the instructions. Return ONLY "
            '{"rules": [<answer for text 1>, <answer for text 2>, ...]} in the same order.\n\n' +
            "\n\n".join(f"Text {i + 1}: " + json.dumps(t, ensure_ascii=False) for i, t in enumerate(texts)))
    remaining = deadline - time.monotonic()
    raw = await asyncio.wait_for(_call_llm(None, user=user), timeout=max(0.5, remaining))
    obj = _extract_json(raw)
    arr = obj.get("rules") if isinstance(obj, dict) else None
    if not isinstance(arr, list) or len(arr) != len(texts):
        raise RuntimeError("batch answer has the wrong shape")
    out = [_normalise(a) for a in arr]
    for t, c in zip(texts, out):
        _cache[_key(t)] = c
    _save()


async def _compile_ruleset(ruleset):
    """Returns the compiled ruleset or raises."""
    enabled = [r for r in ruleset["rules"] if r.get("enabled")]
    deadline = time.monotonic() + COMPILE_TIMEOUT
    todo = list(dict.fromkeys(r["text"] for r in enabled
                              if _key(r["text"]) not in _cache and _key(r["text"]) not in _inflight))
    if len(todo) > 1 and os.environ.get("BATCH_COMPILE", "1") == "1":
        try:
            await _compile_batch(todo, time.monotonic() + min(COMPILE_TIMEOUT, 5.0))
        except Exception:
            pass  # fall back to one request per text below
    compiled = await asyncio.gather(*[compile_text(r["text"], deadline) for r in enabled])
    by_id = {}
    for r, c in zip(enabled, compiled):
        by_id[r["id"]] = c
    rules = []
    for r in ruleset["rules"]:
        c = by_id.get(r["id"]) if r.get("enabled") else None
        rules.append({"id": r["id"], "priority": r["priority"], "enabled": bool(r.get("enabled")),
                      "when": c["when"] if c else {"any": []},
                      "then": c["then"] if c else {"decision": "APPROVE", "reason": "NONE", "freeze": False},
                      "stop": c["stop"] if c else False})
    rules.sort(key=lambda x: (x["priority"], x["id"]))
    return {"version": ruleset.get("version"), "default": ruleset["default"], "rules": rules}


def seed(text, compiled):
    """Put a known translation in the cache (used by tests)."""
    _cache[_key(text)] = _normalise(compiled)


async def compile_ruleset(ruleset):
    """Compiled ruleset (re-uses the compile that started when the ruleset arrived)."""
    sig = json.dumps(ruleset, sort_keys=True)
    fut = _prewarmed.get(sig)
    if fut is None:
        fut = asyncio.ensure_future(_compile_ruleset(ruleset))
        _prewarmed[sig] = fut
    try:
        return await asyncio.shield(fut)
    except Exception:
        _prewarmed.pop(sig, None)
        raise


async def warm_up():
    """Open the HTTPS connection to the LLM at start-up so the first ruleset is not slowed by it."""
    try:
        if _provider() == "gemini":
            await _http().get("https://generativelanguage.googleapis.com/v1beta/models",
                              headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"].strip()})
    except Exception:
        pass
