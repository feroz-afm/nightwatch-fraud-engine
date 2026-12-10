"""Evaluating compiled rules (Rule Language sections 1.1 - 1.6)."""
import unicodedata
from .features import MISSING, is_table_keyword

DECISIONS = {"APPROVE", "HOLD", "DECLINE"}
REASONS = {"ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING",
           "DORMANT_REACTIVATION", "NONE"}
OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"}


def _kind(v):
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "num"
    if isinstance(v, str):
        return "str"
    if v is None:
        return "null"
    if isinstance(v, list):
        return "list"
    return "obj"


def _same(a, b):
    return _kind(a) == _kind(b) and _kind(a) in ("bool", "num", "str") and a == b


def _norm(s):
    return unicodedata.normalize("NFC", s).lower()


def leaf(fact, op, value):
    if op == "is_missing":
        return fact is MISSING or fact is None
    if fact is MISSING or fact is None:
        return False
    if op in ("eq", "neq"):
        if _kind(fact) != _kind(value) or _kind(fact) not in ("bool", "num", "str"):
            return False
        return (fact == value) if op == "eq" else (fact != value)
    if op in ("gt", "gte", "lt", "lte"):
        if _kind(fact) != "num" or _kind(value) != "num":
            return False
        return {"gt": fact > value, "gte": fact >= value, "lt": fact < value, "lte": fact <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list):
            return False
        hit = any(_same(fact, v) for v in value)
        return hit if op == "in" else not hit
    if op == "contains_any":
        if not isinstance(fact, str) or not isinstance(value, list):
            return False
        f = _norm(fact)
        return any(isinstance(v, str) and _norm(v) in f for v in value)
    return False


def evaluate(cond, reader):
    if not isinstance(cond, dict):
        return False
    if "all" in cond:
        return all(evaluate(c, reader) for c in (cond["all"] or []))
    if "any" in cond:
        return any(evaluate(c, reader) for c in (cond["any"] or []))
    if "not" in cond:
        return not evaluate(cond["not"], reader)
    if "fact" in cond:
        return leaf(reader.get(cond["fact"]), cond.get("op"), cond.get("value"))
    return False


def facts_in(cond, out):
    """Collect fact names read by a condition, in order of appearance."""
    if not isinstance(cond, dict):
        return
    for k in ("all", "any"):
        if k in cond:
            for c in cond[k] or []:
                facts_in(c, out)
            return
    if "not" in cond:
        facts_in(cond["not"], out)
        return
    f = cond.get("fact")
    if isinstance(f, str) and f not in out:
        out.append(f)


def check_condition(cond, depth=0):
    """Structural check of a compiled condition. Raises ValueError."""
    if depth > 12 or not isinstance(cond, dict):
        raise ValueError("bad condition")
    keys = set(cond)
    if keys == {"all"} or keys == {"any"}:
        lst = cond[next(iter(keys))]
        if not isinstance(lst, list):
            raise ValueError("all/any must be a list")
        for c in lst:
            check_condition(c, depth + 1)
    elif keys == {"not"}:
        check_condition(cond["not"], depth + 1)
    elif "fact" in keys and "op" in keys:
        if not isinstance(cond["fact"], str) or cond["op"] not in OPS:
            raise ValueError("bad leaf")
        if cond["op"] != "is_missing" and "value" not in cond:
            raise ValueError("leaf without value")
    else:
        raise ValueError("bad condition keys")


def check_compiled(rule):
    check_condition(rule["when"])
    then = rule["then"]
    if then.get("decision") not in DECISIONS or then.get("reason") not in REASONS:
        raise ValueError("bad outcome")
    if not isinstance(rule.get("stop"), bool) or not isinstance(then.get("freeze", False), bool):
        raise ValueError("bad flags")


def reported_facts(ruleset):
    """Built-in facts and features read by the enabled rules (event.* excluded)."""
    names = []
    for r in ruleset["rules"]:
        if not r["enabled"]:
            continue
        tmp = []
        facts_in(r["when"], tmp)
        for f in tmp:
            if f.startswith("event."):
                continue
            if f not in names:
                names.append(f)
    return names


SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def run_ruleset(ruleset, reader):
    """Returns (decision, reason_codes, matched_ids, freeze, facts_dict)."""
    matched = []
    for r in ruleset["rules"]:  # already sorted by (priority, id)
        if not r["enabled"]:
            continue
        if evaluate(r["when"], reader):
            matched.append(r)
            if r["stop"]:
                break
    facts = {}
    for name in reported_facts(ruleset):
        v = reader.get(name)
        if not is_table_keyword(name):
            v = MISSING
        facts[name] = None if v is MISSING else v
    if not matched:
        d = ruleset["default"]
        return d["decision"], [d["reason"]], [], False, facts
    decision = max((r["then"]["decision"] for r in matched), key=lambda x: SEVERITY[x])
    reasons = []
    for r in matched:
        rc = r["then"]["reason"]
        if rc != "NONE" and rc not in reasons:
            reasons.append(rc)
    if not reasons:
        reasons = ["NONE"]
    freeze = decision == "DECLINE" and any(
        r["then"]["decision"] == "DECLINE" and r["then"].get("freeze") for r in matched)
    return decision, reasons, [r["id"] for r in matched], freeze, facts
