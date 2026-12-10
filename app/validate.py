"""Request validation (Problem Statement 7 and 8.4). Returns (status, code) or None."""
from .timeutil import parse_ts, parse_date

EVENT_TYPES = {"ANALYST_VERDICT", "BENEFICIARY_ADD", "BILL_PAY", "CARD_TXN", "DEVICE_CHANGE", "LOGIN",
               "MFS_CASHOUT", "PASSWORD_RESET", "REMITTANCE_IN", "RULES_UPDATE", "SALARY_CREDIT",
               "SESSION_END", "SESSION_START", "SIM_SWAP", "TRANSFER"}
SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}
RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY = {"ONLINE", "POS"}
VERDICTS = {"FRAUD", "LEGIT"}
DECISIONS = {"APPROVE", "HOLD", "DECLINE"}
REASONS = {"ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING",
           "DORMANT_REACTIVATION", "NONE"}

STR, INT, BOOL, OBJ, TS, CUST = "str", "int", "bool", "obj", "ts", "customer"

FIELDS = {
    "ANALYST_VERDICT": [("ref_seq", "posint"), ("verdict", ("enum", VERDICTS))],
    "BENEFICIARY_ADD": [("customer", CUST), ("beneficiary", "beneficiary")],
    "BILL_PAY": [("customer", CUST), ("account_id", STR), ("amount", "amount"), ("biller_category", STR)],
    "CARD_TXN": [("customer", CUST), ("account_id", STR), ("amount", "amount"), ("card_id", STR),
                 ("merchant", "merchant"), ("entry_mode", ("enum", ENTRY))],
    "DEVICE_CHANGE": [("customer", CUST), ("old_device_id", STR), ("new_device_id", STR)],
    "LOGIN": [("customer", CUST), ("device_id", STR), ("geo", STR), ("success", BOOL)],
    "MFS_CASHOUT": [("customer", CUST), ("account_id", STR), ("amount", "amount"), ("agent_id", STR),
                    ("geo", STR), ("memo", "optstr")],
    "PASSWORD_RESET": [("customer", CUST), ("device_id", STR), ("method", STR)],
    "REMITTANCE_IN": [("customer", CUST), ("account_id", STR), ("amount", "amount"), ("source_country", STR)],
    "RULES_UPDATE": [("rules", "ruleset")],
    "SALARY_CREDIT": [("customer", CUST), ("account_id", STR), ("amount", "amount"), ("source", STR)],
    "SESSION_END": [],
    "SESSION_START": [("config", "config")],
    "SIM_SWAP": [("customer", CUST)],
    "TRANSFER": [("customer", CUST), ("account_id", STR), ("amount", "amount"), ("rail", ("enum", RAILS)),
                 ("device_id", STR), ("geo", STR), ("counterparty", "counterparty"), ("memo", "optstr")],
}

MISSING_FIELD = (400, "MISSING_FIELD")
INVALID_FIELD = (400, "INVALID_FIELD")


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


class Bad(Exception):
    def __init__(self, err):
        self.err = err


def _need(obj, key):
    if not isinstance(obj, dict) or key not in obj or obj[key] is None:
        raise Bad(MISSING_FIELD)
    return obj[key]


def _check_obj(v, spec):
    if not isinstance(v, dict):
        raise Bad(INVALID_FIELD)
    for k, kind in spec:
        x = _need(v, k)
        _check(x, kind)


def _check(v, kind):
    if kind == STR:
        if not isinstance(v, str):
            raise Bad(INVALID_FIELD)
    elif kind == INT:
        if not _is_int(v):
            raise Bad(INVALID_FIELD)
    elif kind == "nonneg":
        if not _is_int(v) or v < 0:
            raise Bad(INVALID_FIELD)
    elif kind == "posint" or kind == "amount":
        if not _is_int(v) or v <= 0:
            raise Bad(INVALID_FIELD)
    elif kind == BOOL:
        if not isinstance(v, bool):
            raise Bad(INVALID_FIELD)
    elif kind == TS:
        if parse_ts(v) is None:
            raise Bad(INVALID_FIELD)
    elif isinstance(kind, tuple) and kind[0] == "enum":
        if not isinstance(v, str) or v not in kind[1]:
            raise Bad(INVALID_FIELD)
    elif kind == CUST:
        _check_obj(v, [("id", STR), ("segment", ("enum", SEGMENTS)), ("age_band", ("enum", AGE_BANDS)),
                       ("account_age_days", "nonneg"), ("last_active_days", "nonneg"),
                       ("avg_monthly_out", "nonneg"), ("home_geo", STR)])
    elif kind == "beneficiary":
        _check_obj(v, [("account_id", STR), ("bank", STR), ("name", STR)])
    elif kind == "merchant":
        _check_obj(v, [("id", STR), ("category", STR), ("country", STR)])
    elif kind == "counterparty":
        if not isinstance(v, dict):
            raise Bad(INVALID_FIELD)
        for k in ("account_id", "bank", "name"):
            _check(_need(v, k), STR)
        if "first_seen" not in v:
            raise Bad(MISSING_FIELD)
        if v["first_seen"] is not None and parse_date(v["first_seen"]) is None:
            raise Bad(INVALID_FIELD)
    elif kind == "ruleset":
        _check_ruleset(v)
    elif kind == "config":
        if not isinstance(v, dict):
            raise Bad(INVALID_FIELD)
        for k, kk in (("night_start", TS), ("night_end", TS), ("hold_capacity_per_hour", "nonneg"),
                      ("gap_timeout_ms", "nonneg")):
            _check(_need(v, k), kk)
        accts = _need(v, "accounts")
        if not isinstance(accts, list):
            raise Bad(INVALID_FIELD)
        for a in accts:
            _check_obj(a, [("account_id", STR), ("customer_id", STR), ("balance", INT)])
        _check_ruleset(_need(v, "rules"))


def _check_ruleset(rs):
    if not isinstance(rs, dict):
        raise Bad(INVALID_FIELD)
    _need(rs, "version")
    d = _need(rs, "default")
    if not isinstance(d, dict):
        raise Bad(INVALID_FIELD)
    _check(_need(d, "decision"), ("enum", DECISIONS))
    _check(_need(d, "reason"), ("enum", REASONS))
    rules = _need(rs, "rules")
    if not isinstance(rules, list):
        raise Bad(INVALID_FIELD)
    for r in rules:
        _check_obj(r, [("id", STR), ("priority", INT), ("enabled", BOOL), ("text", STR)])


def validate(ev, sessions):
    """Return None if valid, else (status, code)."""
    try:
        if not isinstance(ev, dict):
            return (400, "MALFORMED_JSON")
        for k in ("session_id", "seq", "type", "ts", "received_at"):
            _need(ev, k)
        if not isinstance(ev["session_id"], str):
            raise Bad(INVALID_FIELD)
        if not _is_int(ev["seq"]) or ev["seq"] < 1:
            raise Bad(INVALID_FIELD)
        if not isinstance(ev["type"], str):
            raise Bad(INVALID_FIELD)
        if ev["type"] not in EVENT_TYPES:
            return (400, "UNKNOWN_TYPE")
        _check(ev["ts"], TS)
        _check(ev["received_at"], TS)
        t = ev["type"]
        for k, kind in FIELDS[t]:
            if kind == "optstr":
                if k in ev and ev[k] is not None and not isinstance(ev[k], str):
                    raise Bad(INVALID_FIELD)
                continue
            _check(_need(ev, k), kind)
        if t == "SESSION_START":
            return None
        s = sessions.get(ev["session_id"])
        if s is None:
            return (400, "UNKNOWN_SESSION")
        if "account_id" in dict(FIELDS[t]) and ev["account_id"] not in s.accounts:
            return (400, "UNKNOWN_ACCOUNT")
        if t == "TRANSFER" and ev["rail"] == "INTERNAL" and ev["counterparty"]["account_id"] not in s.accounts:
            return (400, "UNKNOWN_ACCOUNT")
        return None
    except Bad as b:
        return b.err
