"""Minimal BibTeX parsing (reader) and generation (writer)."""

from __future__ import annotations

import re
from datetime import datetime, timezone

_ENTRY_RE = re.compile(r"@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,")


def parse_bibtex(text: str) -> list[dict]:
    """Parse BibTeX source into [{'type','key','fields': {...}}, ...]."""
    entries: list[dict] = []
    if not text:
        return entries
    pos = 0
    while True:
        m = _ENTRY_RE.search(text, pos)
        if not m:
            break
        etype = m.group(1).lower()
        key = m.group(2).strip()
        depth = 1
        j = m.end()
        in_quote = False
        while j < len(text) and depth > 0:
            c = text[j]
            if in_quote:
                if c == '"' and text[max(0, j - 1)] != "\\":
                    in_quote = False
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            elif c == '"':
                in_quote = True
            j += 1
        body = text[m.end(): j - 1] if depth == 0 else text[m.end(): j]
        pos = j
        fields = _parse_fields(body)
        entries.append({"type": etype, "key": key, "fields": fields})
    return entries


def _parse_fields(body: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    i = 0
    n = len(body)
    matcher = re.compile(r"([A-Za-z][A-Za-z0-9_-]*)\s*=\s*")
    while i < n:
        m = matcher.match(body, i)
        if not m:
            i += 1
            continue
        name = m.group(1).lower()
        i = m.end()
        value, i = _read_value(body, i)
        if name and value is not None:
            fields[name] = value
    return fields


def _read_value(body: str, i: int):
    n = len(body)
    while i < n and body[i] in " \t\r\n":
        i += 1
    if i >= n:
        return None, i
    if body[i] == "{":
        depth, j = 1, i + 1
        while j < n and depth > 0:
            if body[j] == "{":
                depth += 1
            elif body[j] == "}":
                depth -= 1
            j += 1
        return body[i + 1: j - 1].strip(), j
    if body[i] == '"':
        j = i + 1
        depth = 0
        while j < n:
            if body[j] == "{":
                depth += 1
            elif body[j] == "}":
                depth -= 1
            elif body[j] == '"' and depth == 0:
                break
            j += 1
        return body[i + 1: j].strip(), j + 1
    j = i
    while j < n and body[j] not in ",\n}":
        j += 1
    return body[i:j].strip(), j


def bibtex_escape(value: str) -> str:
    return value.replace("\\", r"\\").replace("&", r"\&").replace("%", r"\%")


def build_bibtex(paper) -> str:
    """Generate a BibTeX entry for a paper record."""
    entry_type = "article" if (paper.pub_type or "").lower().startswith("journal") else "inproceedings"
    year = paper.year or ""
    first = (paper.authors[0].split()[-1] if paper.authors else "unknown")
    surname = re.sub(r"[^A-Za-z]", "", first) or "unknown"
    acronym = (paper.venue_acronym or paper.venue_id or "venue").replace("&", "and").replace(" ", "").lower()
    key = f"{surname.lower()}{acronym}{year}"
    lines = [f"@{entry_type}{{{key},"]
    if paper.authors:
        lines.append(f"  author = {{{bibtex_escape(' and '.join(paper.authors))}}},")
    lines.append(f"  title = {{{bibtex_escape(paper.title or '')}}},")
    if entry_type == "inproceedings":
        book = paper.venue_name or paper.venue_acronym or ""
        if year:
            book = f"{book} {year}" if book else str(year)
        lines.append(f"  booktitle = {{{bibtex_escape(book)}}},")
    else:
        lines.append(f"  journal = {{{bibtex_escape(paper.venue_name or paper.venue_acronym or '')}}},")
    if paper.publisher:
        lines.append(f"  publisher = {{{bibtex_escape(paper.publisher)}}},")
    if year:
        lines.append(f"  year = {{{year}}},")
    if paper.published and len(paper.published) >= 7 and paper.date_precision in ("month", "day"):
        lines.append(f"  month = {{{paper.published[5:7]}}},")
    if paper.doi:
        lines.append(f"  doi = {{{paper.doi}}},")
    if paper.pdf_url:
        lines.append(f"  url = {{{paper.pdf_url}}},")
    elif paper.paper_url:
        lines.append(f"  url = {{{paper.paper_url}}},")
    lines.append("}")
    return "\n".join(lines)


def build_citation(paper) -> str:
    """Plain-text citation string assembled from actual record fields only."""
    parts: list[str] = []
    authors = list(paper.authors or [])
    if authors:
        if len(authors) > 6:
            parts.append(", ".join(authors[:6]) + ", et al.")
        elif len(authors) == 1:
            parts.append(authors[0] + ".")
        else:
            parts.append(", ".join(authors[:-1]) + ", and " + authors[-1] + ".")
    if paper.title:
        parts.append(f"“{paper.title}.”")
    if paper.venue_note and not (paper.venue_name or paper.venue_acronym):
        venue_str = paper.venue_note
    else:
        label = paper.venue_name or paper.venue_acronym or ""
        if paper.venue_acronym and paper.venue_acronym not in (paper.venue_name or ""):
            label = f"{paper.venue_name} ({paper.venue_acronym})"
        venue_str = label
    venue_bits: list[str] = []
    if venue_str:
        venue_bits.append(venue_str)
    if paper.year:
        venue_bits.append(str(paper.year))
    if venue_bits:
        verb = "In" if (paper.pub_type or "").lower().startswith(("conf", "work", "post")) or paper.venue_kind in ("conference", "workshop", "group") else ""
        parts.append((verb + " " if verb else "") + ", ".join(venue_bits) + ".")
    if paper.publisher:
        parts.append(paper.publisher + ".")
    if paper.doi:
        parts.append(f"DOI: {paper.doi}.")
    return " ".join(parts)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
