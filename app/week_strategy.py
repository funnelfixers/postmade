"""Reviewable seven-day editorial plan, not an automatic publishing schedule."""
from datetime import date, datetime, timedelta
import re
from . import brand_dna, strategy

GOALS = ("reach", "connection", "trust", "conversion")


def goal(value):
    return value.strip().lower() if isinstance(value, str) and value.strip().lower() in GOALS else ""


def goal_for(brand, value):
    purpose = goal(value)
    return "" if purpose == "conversion" and not (brand.get("offer") or "").strip() else purpose


def series(brand, value):
    if not isinstance(value, str):
        return ""
    return next((name for name in brand_dna.series_names(brand) if name.casefold() == value.strip().casefold()), "")


def _text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ""


def scheduled_dates(items, tz):
    dates = set()
    for item in items:
        pub = item.get("publish") or {}
        if item.get("archived") or pub.get("status") != "planned":
            continue
        try:
            dates.add(datetime.fromtimestamp(pub["at"], tz).date().isoformat())
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
    return dates


def next_week_start(today):
    """The next complete Monday–Sunday week (never a truncated rolling week)."""
    return today + timedelta(days=7 - today.weekday())


def plan_start(value, today):
    """Accept an explicit future start within four weeks; otherwise use next Monday."""
    try:
        start = date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        start = None
    if start is not None and today <= start <= today + timedelta(days=28):
        return start
    return next_week_start(today)


def _shotlist(value):
    if not isinstance(value, list):
        return []
    return [s for x in value[:12] if (s := _text(x, 300))]


def _publish_time(value):
    return value if isinstance(value, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value) else ""


def clean_plan(raw, brand, start, blocked_dates=()):
    """A model suggests offsets; the server supplies actual dates and validates every slot."""
    if not isinstance(raw, list):
        return []
    used_days, used_titles, out = set(), set(), []
    for x in raw:
        if not isinstance(x, dict):
            continue
        offset = x.get("day")
        title, brief = _text(x.get("title"), 80), _text(x.get("brief"), 500)
        fmt, purpose = x.get("format"), goal(x.get("goal"))
        if (type(offset) is not int or not 0 <= offset < 7 or offset in used_days or
                not title or title.casefold() in used_titles or not brief or fmt not in ("reel", "carousel") or not purpose):
            continue
        when = (start + timedelta(days=offset)).isoformat()
        if when in blocked_dates:
            continue
        pillar = strategy.normalize(brand, x.get("pillar"))
        if strategy.pillars(brand) and not pillar:
            continue
        # A conversion post may point to a real existing offer; otherwise build trust first.
        if purpose == "conversion" and not (brand.get("offer") or "").strip():
            continue
        used_days.add(offset)
        used_titles.add(title.casefold())
        out.append({"date": when, "title": title, "brief": brief,
                    "format": fmt, "goal": purpose, "pillar": pillar, "series": series(brand, x.get("series")),
                    "hook": _text(x.get("hook"), 180), "evidence": _text(x.get("evidence"), 300),
                    "ask": _text(x.get("ask"), 240),
                    "shotlist": _shotlist(x.get("shotlist")), "publish_time": _publish_time(x.get("publish_time"))})
    return sorted(out, key=lambda x: x["date"])


def active_slots(plan, today):
    """Past ideas remain in the chat but are not shown as future calendar plans."""
    out = []
    for slot in (plan or {}).get("slots", []):
        try:
            when = date.fromisoformat(slot["date"])
        except (ValueError, KeyError, TypeError):
            continue
        if when >= today:
            out.append(slot)
    return out
