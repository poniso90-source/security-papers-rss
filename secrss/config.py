"""Configuration loading: settings.yaml + venues.yaml, profiles, env overrides."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    pass


def _get(map_, dotted: str, default=None):
    cur: Any = map_
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


class Settings:
    """Dotted-access wrapper over the settings mapping."""

    def __init__(self, data: dict[str, Any]):
        self.data = data or {}

    def get(self, dotted: str, default=None):
        return _get(self.data, dotted, default)

    def __getitem__(self, dotted: str):
        return _get(self.data, dotted, None)


@dataclass
class Venue:
    id: str
    name: str
    acronym: str
    kind: str                     # conference | workshop | group
    field_: str                   # security | systems | software
    publisher: str = ""
    dblp_stream: str = ""
    dblp_extra_streams: list[str] = field(default_factory=list)
    crossref: dict = field(default_factory=dict)
    scraper: dict = field(default_factory=dict)
    booktitle_map: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)

    @property
    def pub_type(self) -> str:
        if self.kind == "workshop":
            return "Workshop paper"
        if self.kind == "conference":
            return "Conference paper"
        return "Research paper"

    def sources(self) -> list[str]:
        out = []
        if self.scraper:
            out.append("scraper")
        if self.crossref:
            out.append("crossref")
        return out


def load_yaml(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_settings(project_root: Path) -> Settings:
    path = project_root / "config" / "settings.yaml"
    return Settings(load_yaml(path))


def load_venues(project_root: Path) -> list[Venue]:
    path = project_root / "config" / "venues.yaml"
    raw = load_yaml(path)
    venues = []
    seen_ids = set()
    for item in raw.get("venues", []):
        vid = str(item.get("id", "")).strip()
        if not vid:
            raise ConfigError("venue without id in venues.yaml")
        if vid in seen_ids:
            raise ConfigError(f"duplicate venue id: {vid}")
        seen_ids.add(vid)
        kind = item.get("kind", "conference")
        if kind not in {"conference", "workshop", "group"}:
            raise ConfigError(f"venue {vid}: invalid kind {kind}")
        venues.append(Venue(
            id=vid,
            name=item.get("name", vid),
            acronym=item.get("acronym", vid),
            kind=kind,
            field_=item.get("field", "security"),
            publisher=item.get("publisher", ""),
            dblp_stream=item.get("dblp_stream", ""),
            dblp_extra_streams=[s for s in (item.get("dblp_extra_streams") or []) if s],
            crossref=item.get("crossref") or {},
            scraper=item.get("scraper") or {},
            booktitle_map=item.get("booktitle_map") or {},
            extra=item.get("extra") or {},
        ))
    if not venues:
        raise ConfigError("venues.yaml contains no venues")
    return venues


def resolve_base_url(settings: Settings) -> str:
    """Base URL of the published site.

    Resolution order: SECRSS_BASE_URL env, GITHUB_REPOSITORY env (derive
    GitHub Pages URL), settings.project.base_url, fallback empty string.
    """
    env = os.environ.get("SECRSS_BASE_URL", "").strip().rstrip("/")
    if env:
        return env + "/"
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if repo and repo.count("/") == 1:
        owner, name = repo.split("/")
        return f"https://{owner}.github.io/{name}/"
    configured = str(settings.get("project.base_url", "") or "").strip().rstrip("/")
    return (configured + "/") if configured else ""


def resolve_contact_email(settings: Settings) -> str:
    env = os.environ.get("SECRSS_CONTACT_EMAIL", "").strip()
    if env:
        return env
    return str(settings.get("project.contact_email", "") or "")


def profile_settings(settings: Settings, profile: str) -> dict:
    profiles = settings.get("profiles", {}) or {}
    if profile not in profiles:
        known = ", ".join(sorted(profiles.keys())) or "none"
        raise ConfigError(f"unknown profile '{profile}' (available: {known})")
    return profiles[profile] or {}


def compute_scraper_years(spec, current_year: int) -> list[int] | str:
    """scraper_years may be an explicit list, an int (years back), 'current',
    or 'venue_start' sentinel handled by the caller."""
    if spec is None:
        return "current"
    if isinstance(spec, str):
        return spec
    if isinstance(spec, int):
        return list(range(current_year - spec + 1, current_year + 1))
    if isinstance(spec, list):
        return [int(y) for y in spec]
    return "current"
