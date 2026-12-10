"""Built-in facts and features of the keyword table (Rule Language section 2).

A feature reads the night's history: every valid, non-duplicate event already
processed in this night, in seq order, whatever decision it got.
"""
from .timeutil import dhaka_hour, dhaka_date, parse_date

MISSING = object()

OUT_TYPES = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
MONEY_OUT = set(OUT_TYPES)
MONEY_IN = {"SALARY_CREDIT", "REMITTANCE_IN"}


def get_path(obj, path):
    """Dotted path lookup. Missing or null -> MISSING."""
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return MISSING
    if cur is None:
        return MISSING
    return cur


def _key(ev, key):
    return get_path(ev, key)


def _num(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _window(history, ev, types, key, minutes, include_current, pred=None):
    """Events of `types` sharing `key` with ev, ts in [t-W, t]. None if ev has no key value."""
    kv = _key(ev, key)
    if kv is MISSING:
        return None
    t = ev["_t"]
    lo = t - minutes * 60
    out = []
    for e in history:
        if e["type"] in types and lo <= e["_t"] <= t and _key(e, key) == kv and type(_key(e, key)) is type(kv):
            if pred is None or pred(e):
                out.append(e)
    if include_current and ev["type"] in types and (pred is None or pred(ev)):
        out.append(ev)
    return out


def _distinct(events, field):
    seen = set()
    for e in events:
        v = get_path(e, field)
        if v is MISSING:
            continue
        seen.add((type(v).__name__, v if not isinstance(v, (dict, list)) else repr(v)))
    return len(seen)


def f_count(types, key, minutes, include_current=False, pred=None):
    def fn(hist, ev, s):
        evs = _window(hist, ev, types, key, minutes, include_current, pred)
        if evs is None:
            return MISSING
        return len(evs)
    return fn


def f_distinct(types, key, minutes, field, include_current=False):
    def fn(hist, ev, s):
        evs = _window(hist, ev, types, key, minutes, include_current)
        if evs is None:
            return MISSING
        return _distinct(evs, field)
    return fn


def f_sum(types, key, minutes, include_current=False, pred=None):
    def fn(hist, ev, s):
        evs = _window(hist, ev, types, key, minutes, include_current, pred)
        if evs is None:
            return MISSING
        tot = 0
        for e in evs:
            a = get_path(e, "amount")
            if _num(a):
                tot += a
        return tot
    return fn


def f_max(types, key, minutes, include_current=False):
    def fn(hist, ev, s):
        evs = _window(hist, ev, types, key, minutes, include_current)
        if evs is None:
            return MISSING
        vals = [get_path(e, "amount") for e in evs]
        vals = [v for v in vals if _num(v)]
        return max(vals) if vals else MISSING
    return fn


def _latest(hist, ev, types, key, pred=None):
    kv = _key(ev, key)
    if kv is MISSING:
        return None, False
    for e in reversed(hist):
        if e["type"] in types and _key(e, key) == kv and type(_key(e, key)) is type(kv):
            if pred is None or pred(e):
                return e, True
    return None, True


def f_latest_field(types, key, field, pred=None):
    def fn(hist, ev, s):
        e, ok = _latest(hist, ev, types, key, pred)
        if not ok or e is None:
            return MISSING
        return get_path(e, field)
    return fn


def f_mins_since(types, key, pred=None):
    def fn(hist, ev, s):
        e, ok = _latest(hist, ev, types, key, pred)
        if not ok or e is None:
            return MISSING
        return (ev["_t"] - e["_t"]) // 60
    return fn


failed = lambda e: e.get("success") is False
succeeded = lambda e: e.get("success") is True


def _amt_ge(n):
    return lambda e: _num(e.get("amount")) and e["amount"] >= n


def _amt_le(n):
    return lambda e: _num(e.get("amount")) and e["amount"] <= n


def _cp_new(e):
    return get_path(e, "counterparty.first_seen") is MISSING


FEATURES = {
    "f.agents_90m": f_distinct(("MFS_CASHOUT",), "account_id", 90, "agent_id", include_current=True),
    "f.bills_20m": f_count(("BILL_PAY",), "account_id", 20),
    "f.card_30m": f_count(("CARD_TXN",), "card_id", 30),
    "f.card_cnt_5m": f_count(("CARD_TXN",), "card_id", 5),
    "f.card_count_10m": f_count(("CARD_TXN",), "card_id", 10),
    "f.card_max_120m": f_max(("CARD_TXN",), "card_id", 120, include_current=True),
    "f.card_max_30m": f_max(("CARD_TXN",), "card_id", 30),
    "f.card_txn_15m": f_count(("CARD_TXN",), "card_id", 15),
    "f.cash_count_60m": f_count(("MFS_CASHOUT",), "customer.id", 60),
    "f.cash_max_45m": f_max(("MFS_CASHOUT",), "account_id", 45),
    "f.cashouts_10m": f_count(("MFS_CASHOUT",), "account_id", 10),
    "f.cp_senders_30m": f_distinct(("TRANSFER",), "counterparty.account_id", 30, "account_id", include_current=True),
    "f.cust_amt_60m": f_sum(("TRANSFER", "LOGIN"), "customer.id", 60),
    "f.dev_big_60m": f_count(("TRANSFER", "MFS_CASHOUT"), "device_id", 60, pred=_amt_ge(10000)),
    "f.dev_fail_30m": f_count(("LOGIN",), "device_id", 30, pred=failed),
    "f.dev_people_60m": f_distinct(("LOGIN", "TRANSFER"), "device_id", 60, "customer.id"),
    "f.devices_60m": f_distinct(("LOGIN",), "customer.id", 60, "device_id"),
    "f.failed_25m": f_count(("LOGIN",), "customer.id", 25, pred=failed),
    "f.last_memo": f_latest_field(("TRANSFER",), "account_id", "memo"),
    "f.last_out_memo": f_latest_field(("TRANSFER", "MFS_CASHOUT"), "account_id", "memo"),
    "f.last_reset_method": f_latest_field(("PASSWORD_RESET",), "customer.id", "method"),
    "f.mins_since_device_change": f_mins_since(("DEVICE_CHANGE",), "customer.id"),
    "f.mins_since_fail": f_mins_since(("LOGIN",), "customer.id", pred=failed),
    "f.mins_since_login": f_mins_since(("LOGIN",), "customer.id", pred=succeeded),
    "f.mins_since_out": f_mins_since(OUT_TYPES, "account_id"),
    "f.mins_since_reset": f_mins_since(("PASSWORD_RESET",), "customer.id"),
    "f.mins_since_sim_swap": f_mins_since(("SIM_SWAP",), "customer.id"),
    "f.new_device": f_latest_field(("DEVICE_CHANGE",), "customer.id", "new_device_id"),
    "f.out_cnt_60m": f_count(OUT_TYPES, "account_id", 60),
    "f.out_new_sum_90m": f_sum(("TRANSFER",), "account_id", 90, pred=_cp_new),
    "f.out_sum_30m_inc": f_sum(OUT_TYPES, "account_id", 30, include_current=True),
    "f.payers_60m": f_distinct(("TRANSFER",), "counterparty.account_id", 60, "account_id"),
    "f.senders_15m": f_distinct(("TRANSFER",), "counterparty.account_id", 15, "account_id", include_current=True),
    "f.senders_to_cp_60m": f_distinct(("TRANSFER",), "counterparty.account_id", 60, "account_id", include_current=True),
    "f.small_card_10m": f_count(("CARD_TXN",), "card_id", 10, pred=_amt_le(100)),
    "f.tr_max_60m": f_max(("TRANSFER",), "account_id", 60),
}
for _n in (20, 30, 45, 60):
    FEATURES[f"f.failed_logins_{_n}m"] = f_count(("LOGIN",), "customer.id", _n, pred=failed)
for _n in (10, 15, 20, 25, 30):
    FEATURES[f"f.out_count_{_n}m"] = f_count(OUT_TYPES, "account_id", _n)
for _n in (15, 30, 60, 90):
    FEATURES[f"f.out_sum_{_n}m"] = f_sum(OUT_TYPES, "account_id", _n)


# ---------------- built-in facts ----------------

def b_account_balance(hist, ev, s):
    if ev["type"] not in MONEY_OUT:
        return MISSING
    return s.avail.get(ev["account_id"], MISSING)


def b_txn_hour(hist, ev, s):
    if ev["type"] not in MONEY_OUT:
        return MISSING
    return dhaka_hour(ev["_t"])


def b_geo_is_home(hist, ev, s):
    if ev["type"] not in MONEY_OUT:
        return MISSING
    geo = get_path(ev, "geo")
    home = get_path(ev, "customer.home_geo")
    if geo is MISSING:
        return MISSING
    return home is not MISSING and geo == home


def b_amount_pct(hist, ev, s):
    if ev["type"] not in MONEY_OUT:
        return MISSING
    avg = get_path(ev, "customer.avg_monthly_out")
    amt = ev.get("amount")
    if not _num(amt) or not _num(avg):
        return MISSING
    return (amt * 100) // max(1, avg)


def _transfer_only(fn):
    def wrap(hist, ev, s):
        if ev["type"] != "TRANSFER":
            return MISSING
        return fn(hist, ev, s)
    return wrap


@_transfer_only
def b_cp_is_new(hist, ev, s):
    return get_path(ev, "counterparty.first_seen") is MISSING


@_transfer_only
def b_cp_first_seen_days(hist, ev, s):
    fs = get_path(ev, "counterparty.first_seen")
    if fs is MISSING:
        return MISSING
    d = parse_date(fs)
    if d is None:
        return MISSING
    return (dhaka_date(ev["_t"]) - d).days


@_transfer_only
def b_cp_confirmed_fraud(hist, ev, s):
    acct = get_path(ev, "counterparty.account_id")
    return acct is not MISSING and acct in s.fraud_payees


@_transfer_only
def b_cp_mins_since_benef(hist, ev, s):
    acct = get_path(ev, "counterparty.account_id")
    cust = get_path(ev, "customer.id")
    if acct is MISSING or cust is MISSING:
        return MISSING
    for e in reversed(hist):
        if e["type"] == "BENEFICIARY_ADD" and get_path(e, "customer.id") == cust \
                and get_path(e, "beneficiary.account_id") == acct:
            return (ev["_t"] - e["_t"]) // 60
    return MISSING


BUILTINS = {
    "account.balance": b_account_balance,
    "txn.hour": b_txn_hour,
    "txn.geo_is_home": b_geo_is_home,
    "txn.amount_pct_of_monthly_avg": b_amount_pct,
    "counterparty.is_new": b_cp_is_new,
    "counterparty.first_seen_days": b_cp_first_seen_days,
    "counterparty.confirmed_fraud": b_cp_confirmed_fraud,
    "counterparty.mins_since_beneficiary_add": b_cp_mins_since_benef,
}


def is_table_keyword(name):
    return name in FEATURES or name in BUILTINS


class FactReader:
    """Computes facts for one event, with caching."""

    def __init__(self, session, ev):
        self.s = session
        self.ev = ev
        self.cache = {}

    def get(self, name):
        if name in self.cache:
            return self.cache[name]
        if not isinstance(name, str):
            v = MISSING
        elif name.startswith("event."):
            v = get_path(self.ev, name[6:])
        elif name in BUILTINS:
            v = BUILTINS[name](self.s.history, self.ev, self.s)
        elif name in FEATURES:
            v = FEATURES[name](self.s.history, self.ev, self.s)
        else:
            v = MISSING
        self.cache[name] = v
        return v
