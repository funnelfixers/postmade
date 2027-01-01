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


def production_key(card_id, day):
    return f"{card_id}:{day}"


def selected_ids(value):
    """Normalize explicit selection, never fall back to the full library."""
    if not isinstance(value, list) or not value or any(not isinstance(x, str) or not x for x in value) or len(set(value)) > 20:
        raise ValueError("Choose 1–20 videos for this reel.")
    return list(dict.fromkeys(value))


def build_draft(slot, clips, note, key):
    """Create one draft request from the saved plan and user-supplied footage."""
    ids = selected_ids([c["id"] for c in clips])
    if slot.get("format") != "reel":
        raise ValueError("This production flow supports reels only.")
    if any(c.get("kind") != "video" or c.get("status") != "ready" or not c.get("file") for c in clips):
        raise ValueError("Wait until every selected video is ready, or remove unavailable clips.")
    shots = "\n".join("- " + s for s in slot.get("shotlist", []))
    text = (
        "Produce this saved editorial reel using ONLY the explicitly selected footage. "
        "The brief and hook are proposed ideas, not proof of facts. "
        "Never invent events, outcomes, timings or private details. If a proposed claim is not supported by the footage or creator's note, omit it or make the text neutral. "
        "Respect the creator's chosen style and Brand DNA; prepare original text and caption. "
        "Do not search for or download music; the creator can add their own sound in the editor.\n"
        f"Series: {slot.get('series', '')}\nTitle: {slot['title']}\n"
        f"Suggested hook: {slot.get('hook', '')}\nBrief: {slot['brief']}\nShot list: {shots}\n"
        f"Open question (not a fact): {slot.get('ask', '')}\nCreator's additional context: {note}"
    )
    return {"title": slot["title"], "kind": "reel", "status": "queued",
            "pillar": slot.get("pillar"), "goal": slot.get("goal"), "series": slot.get("series"),
            "week_production": key,
            "request": {"text": text, "urls": [], "mode": "make", "format": "reel", "effect": None,
                        "footage_ids": ids, "footage_fixed": ids, "sound_auto": False,
                        "session": {"title": slot["title"], "hook": slot.get("hook", "")},
                        "chrono": (slot.get("series") or "").casefold() == "life lately"},
            "log": [], "pending": {"kind": "create", "args": {}}}
