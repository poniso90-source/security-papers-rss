"""Source adapter base + shared helpers."""

from __future__ import annotations


class SourceUnavailable(Exception):
    """Raised when an upstream source cannot be reached (network/anti-bot)."""


def author_name(rec: dict) -> str:
    given = (rec.get("given") or "").strip()
    family = (rec.get("family") or "").strip()
    name = (rec.get("name") or "").strip()
    if given and family:
        return f"{given} {family}"
    return family or name
