"""Restricted Meta Muse Custom Connector. Only creates reviewable week plans."""
import hashlib
import hmac
import json
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from . import brand_dna, config, db, posh, strategy, week_strategy

PATHS = frozenset(("/api/muse/context", "/api/muse/week-plan"))
FORMATS = ("builder_meme", "ai_showcase", "building_in_public", "lifestyle")

def authorized(header):
    token = os.environ.get("MUSE_CONNECTOR_TOKEN", "").strip()
    return len(token) >= 32 and hmac.compare_digest(
        (header or "").encode(), ("Bearer " + token).encode())

def context(brand, items, today):
    return {"timezone": config.TZ, "today": today.isoformat(),
            "formats": list(FORMATS), "posts_per_week": 4,
            "pillars": [p["name"] for p in strategy.pillars(brand)],
            "series": brand_dna.series_names(brand),
            "goals": ["reach", "connection", "trust"],
            "occupied_dates": sorted(week_strategy.scheduled_dates(items, ZoneInfo(config.TZ)))}

def propose(raw, brand, items, today):
    if not isinstance(raw, dict):
        raise ValueError("Expected an object.")
    request_id = raw.get("request_id")
    if not isinstance(request_id, str) or not 1 <= len(request_id) <= 100:
        raise ValueError("A stable request_id is required.")
    try:
        start = date.fromisoformat(raw.get("week_start", ""))
    except (ValueError, TypeError):
        raise ValueError("Use week_start in YYYY-MM-DD format.")
    if not today <= start <= today + timedelta(days=14):
        raise ValueError("Week must start today or within 14 days.")
    entries = raw.get("slots")
    if not isinstance(entries, list) or len(entries) != 4 or any(not isinstance(x, dict) for x in entries):
        raise ValueError("Provide four slots.")
    if sorted(str(x.get("content_format")) for x in entries) != sorted(FORMATS):
        raise ValueError("Include one of each content_format.")
    request_key = hashlib.sha256(request_id.encode()).hexdigest()
    thread_id = "muse-" + request_key[:32]
    fingerprint = hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    existing = db.get(posh.COLLECTION, thread_id)
    if existing:
        if existing.get("muse_request") != fingerprint:
            raise ValueError("request_id already used for a different plan.")
        return {"thread_id": thread_id, "card_id": existing["messages"][1]["cards"][0]["id"], "status": existing["messages"][1]["cards"][0]["status"]}
    mapped = []
    for x in entries:
        brief = x.get("brief")
        if not isinstance(brief, str) or not brief.strip() or len(brief) > 445:
            raise ValueError("Each slot needs a brief of 1–445 characters.")
        if x.get("goal") not in ("reach", "connection", "trust"):
            raise ValueError("Use reach, connection or trust.")
        mapped.append({**x, "format": "reel", "brief": f"[{x['content_format']}] {brief}"})
    slots = week_strategy.clean_plan(mapped, brand, start,
                week_strategy.scheduled_dates(items, ZoneInfo(config.TZ)))
    if len(slots) != 4:
        raise ValueError("All four slots must have distinct available days and titles, a valid pillar and a brief.")
    card_id = db.new_id()
    turn_id = db.new_id()
    card = {"id": card_id, "type": "week_plan", "status": "proposed",
            "payload": {"slots": slots, "strategy_key": strategy.fingerprint(brand), "source": "meta_muse"}}
    # One atomic insert means a retry cannot create a duplicate or half-written thread.
    thread = {"mode": "talk", "schema_version": 1, "title": f"Muse · {start.isoformat()}",
              "muse_request": fingerprint,
              "messages": [
                  {"id": db.new_id(), "turn_id": turn_id, "role": "user", "selection": None,
                   "text": "Import the weekly content plan supplied by Meta Muse for my review."},
                  {"id": db.new_id(), "turn_id": turn_id, "role": "assistant", "selection": None,
                   "text": "Meta Muse supplied this draft. Review the four ideas and save the week if you agree. No posts have been rendered or scheduled.", "cards": [card]}]}
    if not db.insert_once(posh.COLLECTION, thread_id, thread):
        existing = db.get(posh.COLLECTION, thread_id)
        if not existing or existing.get("muse_request") != fingerprint:
            raise ValueError("request_id already used for a different plan.")
        card = existing["messages"][1]["cards"][0]
    return {"thread_id": thread_id, "card_id": card["id"], "status": card["status"]}
