"""Paper record model and field ranking used for cross-source merging."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field, fields
from typing import Any

SCALAR_FIELDS = (
    "title", "abstract", "doi", "paper_url", "publisher_url", "pdf_url",
    "published", "date_precision", "pub_type", "publisher", "citation",
    "bibtex",
)
LIST_FIELDS = ("authors", "keywords", "sources")
LIST_UNION_FIELDS = ("keywords", "sources")

# Lower rank wins when the same field is provided by multiple sources.
SOURCE_RANK = {
    "generic": 10,
    "usenix": 10,
    "ndss": 10,
    "vusec": 10,
    "ieee": 10,
    "crossref": 20,
    "openalex": 30,
    "dblp": 40,
}


def source_rank(source: str) -> int:
    return SOURCE_RANK.get((source or "").lower(), 50)


@dataclass
class Paper:
    id: str
    title: str = ""
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    doi: str = ""
    paper_url: str = ""
    publisher_url: str = ""
    pdf_url: str = ""
    venue_id: str = ""
    venue_name: str = ""
    venue_acronym: str = ""
    venue_kind: str = ""          # conference | workshop | group
    venue_note: str = ""          # raw venue label when the venue was not recognized
    year: int | None = None
    published: str = ""           # ISO: YYYY / YYYY-MM / YYYY-MM-DD
    date_precision: str = ""      # year | month | day
    pub_type: str = ""            # Conference paper, Workshop paper, ...
    publisher: str = ""
    keywords: list[str] = field(default_factory=list)
    citation: str = ""
    bibtex: str = ""
    source: str = ""              # source that first discovered the record
    sources: list[str] = field(default_factory=list)  # all contributing sources
    first_seen: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Paper":
        names = {f.name for f in fields(cls)}
        clean = {k: v for k, v in (data or {}).items() if k in names}
        return cls(**clean)


def make_paper_id(doi: str, venue_id: str, title: str) -> str:
    """Stable paper id: DOI-based when available, otherwise title hash."""
    from .normalize import norm_doi, norm_title

    d = norm_doi(doi)
    if d:
        return f"doi:{d}"
    nt = norm_title(title) or "untitled"
    digest = hashlib.sha1(f"{venue_id}|{nt}".encode("utf-8")).hexdigest()[:16]
    return f"t:{digest}"
