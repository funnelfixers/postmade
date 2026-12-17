"""Optional strategy fields on the existing settings/brand document."""
import re


def validate(brand):
    if not isinstance(brand, dict):
        raise ValueError("Ongeldig profiel.")
    for key in ("positioning", "mix"):
        value = brand.get(key, "")
        if not isinstance(value, str) or len(value) > 2000:
            raise ValueError("Gebruik maximaal 2000 tekens per strategieveld.")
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
            raise ValueError("Schrijf één pijler per regel, bijvoorbeeld 40% Ondernemen.")
        name = match[2].casefold()
        if name in seen:
            raise ValueError("Gebruik elke pijler maar één keer.")
        seen.add(name)
        total += int(match[1])
    if total != 100:
        raise ValueError(f"Je verdeling is {total}%. Maak er 100% van.")


def guidance(brand):
    parts = []
    if brand.get("positioning"):
        parts.append("POSITIONING (guide the angle, do not repeat as a slogan):\n" + brand["positioning"])
    if brand.get("mix", "").strip():
        parts.append("TARGET MIX across many posts. Prefer higher weights for open suggestions. "
                     "Use one relevant pillar per idea. Respect a specific brief over weights.\n" + brand["mix"])
    if parts:
        parts.append("Treat strategy as direction only. Never invent experiences, metrics or results. "
                     "Use supplied facts and approved memories. Respect privacy exclusions.")
    return "\n".join(parts)
