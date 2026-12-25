"""VUSec group publications scraper (vusec.net BibTeX export).

Parses the group's official Zotero/BibTeX export. Each publication keeps the
actual conference or workshop where it appeared: the booktitle is mapped to
configured venues when recognized; otherwise the paper stays in the VUSec
feed with the original venue label preserved in the citation.
"""

from __future__ import annotations

import logging
import re

from ..bibtex import parse_bibtex, utc_now_iso
from ..models import Paper, make_paper_id
from ..normalize import (build_date, latex_clean, norm_doi, parse_month,
                         split_bibtex_authors, venue_label_key)

log = logging.getLogger("secrss.vusec")

DEFAULT_BIB_URL = "https://download.vusec.net/papers/zotero.php?tag=&full=1&format=bibtex&sort=date"

_TYPE_KEYWORD_TO_PUBTYPE = {
    "type_conf": "Conference paper",
    "type_ws": "Workshop paper",
    "type_journal": "Journal paper",
    "type_book": "Book chapter",
    "type_mag": "Magazine article",
}


def _extract_urls(url_field: str) -> tuple[str, str]:
    """VUSec encodes 'Paper=https://... Code=https://...' in the url field."""
    paper_url, code_url = "", ""
    if not url_field:
        return "", ""
    for part in re.split(r"\s+", url_field.strip()):
        if "=" in part:
            key, _, value = part.partition("=")
            value = value.strip()
            if key.lower() == "paper" and value:
                paper_url = value
            elif key.lower() == "code" and value:
                code_url = value
        elif part.startswith("http"):
            paper_url = paper_url or part
    if not paper_url and code_url:
        paper_url = code_url
    return paper_url, code_url


def _clean_keywords(raw: str) -> tuple[list[str], str]:
    """Split VUSec keyword tags; infer publication type; drop internal tags."""
    kws = []
    pub_type = ""
    for tag in re.split(r"[,;]", raw or ""):
        tag = tag.strip().replace("\\_", "_").strip()
        if not tag:
            continue
        if tag in _TYPE_KEYWORD_TO_PUBTYPE:
            pub_type = _TYPE_KEYWORD_TO_PUBTYPE[tag]
            continue
        spaced = tag.replace("_", " ").strip()
        if spaced.startswith(("type ", "class ", "proj ")):
            continue
        if spaced:
            kws.append(spaced)
    return kws[:4], pub_type


def fetch_venue(venue, ctx):
    bib_url = venue.scraper.get("bib_url", DEFAULT_BIB_URL)
    resp = ctx.http.get(bib_url, ttl_hours=24)
    if not resp.ok:
        log.warning("vusec: bib export unavailable (HTTP %s)", resp.status)
        ctx.mark_source(venue.id, "vusec", papers=0)
        return
    entries = parse_bibtex(resp.text)
    mapping = {venue_label_key(k): v for k, v in (venue.booktitle_map or {}).items()}
    venues_by_id = ctx.venues_by_id
    total, routed = 0, 0
    for entry in entries:
        f = entry.get("fields") or {}
        title = latex_clean(f.get("title"))
        if not title:
            continue
        booktitle = latex_clean(f.get("booktitle") or f.get("journal") or "")
        target_id = mapping.get(venue_label_key(booktitle)) if booktitle else ""
        target = venues_by_id.get(target_id) if target_id else None

        authors = split_bibtex_authors(f.get("author"))
        year = None
        try:
            year = int(str(f.get("year", "")).strip()) if f.get("year") else None
        except ValueError:
            year = None
        month = parse_month(f.get("month"))
        published, precision = build_date(year, month)

        paper_url, code_url = _extract_urls(f.get("url", ""))
        pdf_url = paper_url if paper_url.lower().endswith(".pdf") else ""
        landing = "" if pdf_url else paper_url
        doi = norm_doi(f.get("doi"))
        keywords, tag_pub_type = _clean_keywords(f.get("keywords", ""))

        if target is not None:
            venue_id, venue_name, venue_acronym = target.id, target.name, target.acronym
            venue_kind = target.kind
            venue_note = ""
            publisher = target.publisher
            pub_type_default = target.pub_type
        else:
            venue_id, venue_name, venue_acronym = venue.id, venue.name, venue.acronym
            venue_kind = venue.kind
            venue_note = booktitle
            publisher = ""
            pub_type_default = "Research paper"

        pub_type = tag_pub_type or pub_type_default
        paper = Paper(
            id=make_paper_id(doi, venue_id, title),
            title=title,
            authors=authors,
            abstract=latex_clean(f.get("abstract") or ""),
            doi=doi,
            paper_url=landing or pdf_url or "",
            publisher_url=landing or "",
            pdf_url=pdf_url,
            venue_id=venue_id,
            venue_name=venue_name,
            venue_acronym=venue_acronym,
            venue_kind=venue_kind,
            venue_note=venue_note,
            year=year,
            published=published,
            date_precision=precision,
            pub_type=pub_type,
            publisher=publisher,
            keywords=keywords,
            source="vusec",
            sources=["vusec"],
            first_seen=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        total += 1
        if target is not None and target.id != venue.id:
            routed += 1
        yield paper
    log.info("vusec: parsed %d publications (%d routed to known venues)", total, routed)
    ctx.mark_source(venue.id, "vusec", papers=total)
