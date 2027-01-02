"""Content strategy based on explicitly tracked Postmade publications and plans."""
import hashlib
import json
import re
import time
from . import brand_dna, studio

DAY = 86400
POSTED_DAYS = 30
PLANNED_DAYS = 7


def pillars(brand):
    """Existing profiles without a valid content mix retain the old behavior."""
    try:
        brand_dna.validate(brand)
    except ValueError:
        return []
    out = []
    for line in brand.get("mix", "").splitlines():
        match = re.fullmatch(r"([1-9][0-9]{0,2})%\s+(.+)", line.strip())
        if match:
            out.append({"name": match[2], "target": int(match[1])})
    return out


def normalize(brand, value):
    if not isinstance(value, str):
        return ""
    return next((p["name"] for p in pillars(brand)
                 if p["name"].casefold() == value.strip().casefold()), "")


def choose_label(brand, existing, generated):
    """Keep the creator's explicit selection; otherwise accept only a configured AI label."""
    return normalize(brand, existing) or normalize(brand, generated)


def label_instruction(brand):
    names = [p["name"] for p in pillars(brand)]
    series = brand_dna.series_names(brand)
    if not names and not any(brand.get(k) for k in brand_dna.FIELDS):
        return ""
    parts = ['Add a top-level JSON field "goal": reach, connection, trust, or conversion. '
             'Choose the main strategic purpose of this post. Conversion requires a real offer and relevant brief.']
    if names:
        parts.append('Add a top-level JSON field "pillar" containing exactly one of these configured names: '
                     + json.dumps(names, ensure_ascii=False)
                     + '. Classify the actual subject; do not change it to fit. Use an empty string if none fits.')
    if series:
        parts.append('Add a top-level JSON field "series" with a matching configured series name or empty string: '
                     + json.dumps(series, ensure_ascii=False))
    return ' '.join(parts) + ' These are metadata only; never include labels in on-screen text or caption.'


def fingerprint(brand):
    relevant = {k: brand.get(k) for k in ("positioning", "mix", "audience", "tone", "lang", "pillars", "values", "story", "offer", *brand_dna.FIELDS)}
    return hashlib.sha256(json.dumps(relevant, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def summary(brand, items, now=None):
    """Rolling 30 days of confirmed posts + next 7 days of scheduled, non-archived posts."""
    now = time.time() if now is None else now
    rows = [{**p, "posted": 0, "planned": 0, "count": 0} for p in pillars(brand)]
    by_name = {r["name"].casefold(): r for r in rows}
    unclassified = {"posted": 0, "planned": 0}
    totals = {"posted": 0, "planned": 0}
    for item in items:
        if item.get("kind") == "concept" or studio.extra_version(item):
            continue
        pub = item.get("publish") or {}
        status = pub.get("status")
        if status == "posted":
            ts = pub.get("at_done") or pub.get("at")
            if not isinstance(ts, (int, float)) or not now - POSTED_DAYS * DAY <= ts <= now:
                continue
        elif status == "planned":
            ts = pub.get("at")
            if item.get("archived") or not isinstance(ts, (int, float)) or not now <= ts <= now + PLANNED_DAYS * DAY:
                continue
        else:
            continue
        totals[status] += 1
        name = item.get("pillar")
        row = by_name.get(name.strip().casefold()) if isinstance(name, str) else None
        if row is None:
            unclassified[status] += 1
        else:
            row[status] += 1
            row["count"] += 1
    classified = sum(row["count"] for row in rows)
    for row in rows:
        row["actual"] = round(100 * row["count"] / classified, 1) if classified else None
    return {"pillars": rows, "classified": classified, "unclassified": sum(unclassified.values()),
            "unclassified_posted": unclassified["posted"], "unclassified_planned": unclassified["planned"],
            "posted": totals["posted"], "planned": totals["planned"],
            "posted_days": POSTED_DAYS, "planned_days": PLANNED_DAYS}


def next_pillars(report, n=3):
    """Rank the next slots by target deficit. Vary suggestions while choices remain.
    Only real tagged posts/plans count; previews never become publications.
    """
    rows = report["pillars"]
    counts = {r["name"]: r["count"] for r in rows}
    total = sum(counts.values())
    used = set()
    selected = []
    for _ in range(n):
        candidates = [r for r in rows if r["name"] not in used]
        if not candidates:
            candidates = rows
            used.clear()
        if not candidates:
            break
        # Compare integer deficits at the next total, so ties are reproducible.
        winner = max(candidates, key=lambda r: (r["target"] * (total + 1) - 100 * counts[r["name"]],
                                                r["target"]))
        name = winner["name"]
        selected.append(name)
        used.add(name)
        counts[name] += 1
        total += 1
    return selected

