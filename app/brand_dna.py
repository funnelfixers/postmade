"""Optional strategy fields on the existing settings/brand document."""
import re

# These fields are user-editable, not facts about results or experiences.
FIELDS = {
    "mission": "Mission",
    "beliefs": "Beliefs & what I stand against",
    "audience_pains": "Audience problems",
    "audience_desires": "Audience desires",
    "audience_language": "Audience language",
    "brand_ip": "Brand IP / own concepts",
    "series": "Recurring content series",
    "cadence": "Content cadence",
    "growth_goal": "Growth goal",
}
PROPOSAL_FIELDS = {**FIELDS, "positioning": "Positioning", "mix": "Content mix",
                   "audience": "Target audience", "values": "Core values"}


def validate(brand):
    if not isinstance(brand, dict):
        raise ValueError("Invalid profile.")
    for key in ("positioning", "mix", "story", "offer", *FIELDS):
        value = brand.get(key, "")
        if not isinstance(value, str) or len(value) > 2000:
            raise ValueError("Use up to 2,000 characters per strategy field.")
    mix = brand.get("mix", "").strip()
    if not mix:
        return
    seen = set()
    total = 0
    for line in mix.splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([1-9][0-9]{0,2})%\s+(.+)", line.strip())
        if not match:
            raise ValueError("Enter one pillar per line, e.g. 40% Entrepreneurship.")
        name = match[2].casefold()
        if name in seen:
            raise ValueError("Use each pillar only once.")
        seen.add(name)
        total += int(match[1])
    if total != 100:
        raise ValueError(f"Your distribution is {total}%. Make it 100%.")


def changes(raw, brand):
    """Only explicit strategy fields; preserve everything else and capture a per-field review snapshot."""
    if not isinstance(raw, dict):
        return {}
    out = {k: v.strip() for k, v in raw.items()
           if k in PROPOSAL_FIELDS and isinstance(v, str) and len(v) <= 2000
           and v.strip() != (brand.get(k) or "").strip()}
    if not out:
        return {}
    try:
        validate({**brand, **out})
    except ValueError:
        return {}
    return out


def series_names(brand):
    """One named series per line; optional description follows a pipe."""
    raw = brand.get("series") or ""
    if not isinstance(raw, str):
        return []
    out = []
    for line in raw.splitlines():
        name = line.split("|", 1)[0].strip()
        if name and len(name) <= 100 and not any(x.casefold() == name.casefold() for x in out):
            out.append(name)
    return out[:20]


def guidance(brand):
    parts = []
    if brand.get("positioning"):
        parts.append("POSITIONING (guide the angle, do not repeat as a slogan):\n" + brand["positioning"])
    if brand.get("mix", "").strip():
        parts.append("TARGET MIX across many posts. Prefer higher weights for open suggestions. "
                     "Use one relevant pillar per idea. Respect a specific brief over weights.\n" + brand["mix"])
    for key, label in FIELDS.items():
        value = brand.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(label.upper() + ":\n" + value.strip())
    if parts:
        parts.append("Treat strategy as direction only. Never invent experiences, metrics or results. "
                     "Use supplied facts and approved memories. Respect privacy exclusions.")
    if any(brand.get(k) for k in FIELDS):
        parts.append("Apply the mission and beliefs through relevant real stories, not repeated slogans. "
                     "Audience problems, aspirations and words are hypotheses/preferences unless verified; do not claim research that was not supplied. "
                     "Use named brand IP when it genuinely fits; do not claim invented proprietary frameworks or outcomes. "
                     "Use a named recurring series only when the subject fits its promise; never force a series or CTA. "
                     "Balance reach, connection, trust and conversion across a week; conversion only when a real offer exists. "
                     "Respect the user's explicit brief over all strategic preferences.")
    return "\n".join(parts)
