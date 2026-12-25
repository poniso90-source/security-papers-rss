"""Crossref REST API adapter — official publisher-registered metadata.

Covers ACM, IEEE, Springer, and other publishers that register proceedings
with Crossref. Polite pool: mailto parameter + descriptive User-Agent.
"""

from __future__ import annotations

import logging
import time

from ..bibtex import utc_now_iso
from ..models import Paper, make_paper_id
from ..normalize import build_date, clean_abstract, doi_url, norm_doi, clean_text
from .base import author_name

log = logging.getLogger("secrss.crossref")

BASE = "https://api.crossref.org/works"
SELECT = ("DOI,title,author,abstract,issued,container-title,publisher,type,"
          "subject,issue,volume,page,URL")
_REQUEST_INTERVAL = 1.05  # polite pool: ~1 request/second


def _date_parts(rec: dict):
    for key in ("published", "issued", "published-print", "published-online"):
        node = rec.get(key) or {}
        parts = node.get("date-parts") or []
        if parts and parts[0]:
            vals = list(parts[0])
            while len(vals) < 3:
                vals.append(None)
            return vals[0], vals[1], vals[2]
    return None, None, None


def _match_record(q: dict, rec: dict) -> bool:
    containers = clean_text(" ".join(rec.get("container-title") or [])).casefold()
    tokens = [str(t).casefold() for t in (q.get("container") or [])]
    if tokens and not any(t and t in containers for t in tokens):
        return False
    for token in q.get("exclude") or []:
        if token.casefold() in containers:
            return False
    issues = q.get("issues") or []
    if issues:
        issue = str(rec.get("issue") or "").casefold()
        if not any(issue.startswith(str(i).casefold()) for i in issues):
            return False
    prefixes = q.get("prefixes") or []
    doi = str(rec.get("DOI") or "").lower()
    if prefixes and not any(doi.startswith(f"{p.lower()}/") for p in prefixes):
        return False
    return True


# Front/back matter and non-paper components that publishers register in
# proceedings volumes; these are not research papers.
_TITLE_STOPLIST = {
    "poster", "posters", "tutorial", "tutorials", "demo", "demos", "keynote",
    "keynote speech", "panel", "panels", "welcome", "front matter", "back matter",
    "table of contents", "blank page", "copyright notice", "cover", "index",
    "title page", "program committee", "reviewers", "message from the chairs",
    "organization", "author index", "subject index", "foreword", "preface",
}


def _is_nonpaper_title(title: str) -> bool:
    from ..normalize import norm_title
    t = norm_title(title)
    if len(t) < 6:
        return True
    stripped = t.strip("[]() ")
    return stripped in _TITLE_STOPLIST or stripped.rstrip("s") in {
        "front matter", "back matter", "copyright notice", "table of content"}


def _record_to_paper(venue, q: dict, rec: dict) -> Paper | None:
    titles = rec.get("title") or []
    title = clean_text(titles[0]) if titles else ""
    if not title:
        return None
    if _is_nonpaper_title(title):
        return None
    doi = norm_doi(rec.get("DOI"))
    y, m, d = _date_parts(rec)
    published, precision = build_date(y, m, d)
    year = y
    if not year:
        year = rec.get("issued", {}).get("date-parts", [[None]])[0][0]
    authors = []
    for a in rec.get("author") or []:
        name = author_name(a)
        if name:
            authors.append(name)
    keywords = []
    for s in rec.get("subject") or []:
        s = clean_text(str(s))
        if s and s not in keywords:
            keywords.append(s)
    rec_type = (rec.get("type") or "").lower()
    if q.get("pub_type"):
        pub_type = str(q["pub_type"])
    elif rec_type.startswith("journal"):
        pub_type = "Journal paper"
    else:
        pub_type = venue.pub_type
    paper = Paper(
        id=make_paper_id(doi, venue.id, title),
        title=title,
        authors=authors,
        abstract=clean_abstract(rec.get("abstract") or ""),
        doi=doi,
        paper_url=doi_url(doi) or clean_text(rec.get("URL") or ""),
        publisher_url=doi_url(doi),
        pdf_url="",
        venue_id=venue.id,
        venue_name=venue.name,
        venue_acronym=venue.acronym,
        venue_kind=venue.kind,
        year=int(year) if year else None,
        published=published,
        date_precision=precision,
        pub_type=pub_type,
        publisher=clean_text(rec.get("publisher") or ""),
        keywords=keywords[:6],
        source="crossref",
        sources=["crossref"],
        first_seen=utc_now_iso(),
        updated_at=utc_now_iso(),
    )
    return paper


def fetch_venue(venue, ctx):
    """Yield Paper records for one venue from Crossref.

    Uses offset pagination over relevance-ranked results (cursor deep-paging
    degrades relevance ordering badly for fuzzy container-title queries), and
    stops after several consecutive empty pages.
    """
    cr = venue.crossref
    if not cr:
        return
    queries = cr.get("queries") or [cr]
    rows = int(ctx.settings.get("sources.crossref.rows", 500))
    walk_rows = int(ctx.settings.get("sources.crossref.walk_rows", 1000))
    max_pages = int(ctx.settings.get("sources.crossref.max_pages", 30))
    early_stop = bool(ctx.profile.get("crossref_early_stop", True))
    empty_limit = 3
    offset_cap = 9500          # Crossref serves offset+rows up to 10000
    from_date = ctx.crossref_from_date(venue)
    contact = ctx.contact_email

    found = 0
    for q in queries:
        q_type = q.get("type", "proceedings-article")
        containers = " ".join(q.get("container") or [])
        # one server-side query per DOI prefix: constraining the candidate set
        # server-side puts exact container matches at the top of the ranking
        walk_issns = q.get("issns") or []
        hint = str(q.get("query_hint") or "").strip()
        query_title = f"{containers} {hint}".strip()
        if walk_issns:
            # ISSN-scoped walk: the candidate set is a proceedings series
            # (e.g. LNCS/LNICST) for the whole window; walk everything and
            # rely on post-filtering instead of relevance ranking.
            query_prefixes = q.get("prefixes") or [None]
        else:
            query_prefixes = q.get("prefixes") or [None]
        for prefix in query_prefixes:
            if walk_issns:
                base_filters = [f"type:{q_type}", f"from-pub-date:{from_date}"]
                for issn in walk_issns:
                    base_filters.append(f"issn:{issn}")
            else:
                base_filters = [f"type:{q_type}", f"from-pub-date:{from_date}"]
            if prefix:
                base_filters.append(f"prefix:{prefix}")
            page_rows = walk_rows if walk_issns else rows
            base_params = {
                "query.container-title": query_title,
                "filter": ",".join(base_filters),
                "rows": str(page_rows),
                "select": SELECT,
            }
            if contact:
                base_params["mailto"] = contact
            offset = 0
            pages = 0
            consecutive_empty = 0
            while pages < max_pages and offset <= offset_cap:
                params = dict(base_params)
                params["offset"] = str(offset)
                resp = ctx.http.get(BASE, params=params, ttl_hours=6)
                if not resp.ok:
                    log.warning("crossref: %s HTTP %s (stopping)", venue.id, resp.status)
                    break
                try:
                    import json
                    data = json.loads(resp.text)
                except ValueError:
                    log.warning("crossref: %s bad JSON (stopping)", venue.id)
                    break
                message = data.get("message") or {}
                items = message.get("items") or []
                if not items:
                    break
                matched = 0
                for rec in items:
                    if not _match_record(q, rec):
                        continue
                    paper = _record_to_paper(venue, q, rec)
                    if paper is None:
                        continue
                    found += 1
                    matched += 1
                    yield paper
                pages += 1
                if len(items) < page_rows:
                    break
                if (not walk_issns) and early_stop and matched == 0:
                    consecutive_empty += 1
                    if consecutive_empty >= empty_limit:
                        log.debug("crossref: %s early stop after %d empty pages", venue.id, pages)
                        break
                else:
                    consecutive_empty = 0
                offset += len(items)
                time.sleep(_REQUEST_INTERVAL)
    if found:
        log.info("crossref: %s -> %d papers (from %s)", venue.id, found, from_date)
    ctx.mark_source(venue.id, "crossref", papers=found)
