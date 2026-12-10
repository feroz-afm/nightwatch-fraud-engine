"""Timestamps are sent as YYYY-MM-DDTHH:MM:SS+06:00 (Dhaka time)."""
import re
from datetime import datetime, date, timedelta, timezone

DHAKA = timezone(timedelta(hours=6))
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_ts(s):
    """Return epoch seconds (int) or None if the string is not a valid timestamp."""
    if not isinstance(s, str) or not TS_RE.match(s):
        return None
    try:
        dt = datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=DHAKA)
    except ValueError:
        return None
    return int(dt.timestamp())


def parse_date(s):
    if not isinstance(s, str) or not DATE_RE.match(s):
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def dhaka_dt(epoch):
    return datetime.fromtimestamp(epoch, DHAKA)


def dhaka_hour(epoch):
    return dhaka_dt(epoch).hour


def dhaka_hour_bucket(epoch):
    d = dhaka_dt(epoch)
    return (d.year, d.month, d.day, d.hour)


def dhaka_date(epoch) -> date:
    return dhaka_dt(epoch).date()
