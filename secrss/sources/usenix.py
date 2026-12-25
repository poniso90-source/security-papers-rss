"""USENIX official-site scraper (usenix.org).

Handles USENIX Security, ATC, OSDI, SOUPS, WOOT, and any other usenix.org
conference or workshop whose papers are exposed as /presentation/ pages.
Parses the official Highwire citation_* meta tags, the Drupal abstract field
and the public PDF links.
"""

from __future__ import annotations

import html as html_mod
import logging
import re
from ..bibtex import utc_now_iso
from ..http import fetch_many
from ..models import Paper, make_paper_id
from ..normalize import build_date, clean_abstract, parse_month

log = logging.getLogger("secrss.usenix")

_MONTH_RE = re.compile(
    r"([A-Z][a-z]+)\s+(\d{1,2})\s*(?:[–—\-]\s*\d{1,2})?\s*,?\s+(\d{4})")


def _slug_for(venue, year: int) -> str | None:
    tpl = venue.scraper.get("slug")
    if not tpl:
        return None
    return tpl.format(yy=f"{year % 100:02d}", yyyy=year)


def _listing_url(venue, slug: str) -> str:
    listing = venue.scraper.get("listing", "technical-sessions")
    return f"https://www.usenix.org/conference/{slug}/{listing}"


def _event_date(ctx, slug: str):
    """Conference start date from the official conference page (day precision)."""
    resp = ctx.http.get(f"https://www.usenix.org/conference/{slug}", ttl_hours=168)
    if not resp.ok:
        return ""
    text = html_mod.unescape(resp.text)
    m = _MONTH_RE.search(text)
    if not m:
        return ""
    month = parse_month(m.group(1))
    if not month:
        return ""
    try:
        day = int(m.group(2))
        year = int(m.group(3))
    except ValueError:
        return ""
    if not 1 <= day <= 31:
        return ""
    published, precision = build_date(year, month, day)
    return published if precision == "day" else ""


def _choose_pdf(href_list: list[str]) -> str:
    best = ""
    best_key = None
    for href in href_list:
        low = href.lower()
        penalty = 0
        if "prepub" in low:
            penalty += 2
        if "/conference/" in low:
            penalty += 1
        key = (penalty, len(href))
        if best_key is None or key < best_key:
            best_key = key
            best = href
    return best


def _parse_paper_page(resp, venue, year: int, url: str, event_date: str) -> Paper | None:
    from bs4 import BeautifulSoup

    if not resp.ok:
        return None
    soup = BeautifulSoup(resp.text, "lxml")
    node = soup.select_one("article.node-paper")
    if node is None:
        return None  # panels/keynotes/posters use other node types

    title = ""
    meta = soup.find("meta", attrs={"name": "citation_title"})
    if meta and meta.get("content"):
        title = html_mod.unescape(meta["content"]).strip()
        # USENIX keeps BibTeX-style acronym braces in citation_title
        title = title.replace("{", "").replace("}", "").strip()
    if not title:
        h1 = soup.find("h1")
        title = h1.get_text(" ", strip=True) if h1 else ""
    if not title:
        return None

    authors = []
    for meta in soup.find_all("meta", attrs={"name": "citation_author"}):
        name = html_mod.unescape(meta.get("content", "")).strip()
        if name and name not in authors:
            authors.append(name)
    if not authors:
        block = soup.select_one(".field-name-field-paper-people-text")
        if block:
            from ..normalize import split_authors
            authors = split_authors(block.get_text(" ", strip=True))

    abstract = ""
    block = soup.select_one(".field-name-field-paper-description")
    if block:
        abstract = clean_abstract(block.get_text(" ", strip=True))

    pdfs = [a.get("href", "") for a in soup.select('a[href$=".pdf"]')]
    pdf = _choose_pdf([p for p in pdfs if p])
    if pdf.startswith("/"):
        pdf = "https://www.usenix.org" + pdf

    published = event_date or ""
    precision = "day" if event_date else ""
    if not published:
        published, precision = build_date(year)
    return Paper(
        id=make_paper_id("", venue.id, title),
        title=title,
        authors=authors,
        abstract=abstract,
        doi="",
        paper_url=url,
        publisher_url=url,
        pdf_url=pdf,
        venue_id=venue.id,
        venue_name=venue.name,
        venue_acronym=venue.acronym,
        venue_kind=venue.kind,
        year=year,
        published=published,
        date_precision=precision,
        pub_type=venue.pub_type,
        publisher=venue.publisher or "USENIX Association",
        keywords=[],
        source="usenix",
        sources=["usenix"],
        first_seen=utc_now_iso(),
        updated_at=utc_now_iso(),
    )


def _make_page_job(ctx, venue, year, path, event_date):
    def job():
        url = "https://www.usenix.org" + path
        resp = ctx.http.get(url, ttl_hours=720)
        return _parse_paper_page(resp, venue, year, url, event_date)
    return job


def fetch_venue(venue, ctx):
    years = ctx.scraper_years_for(venue)
    workers = int(ctx.settings.get("fetch.workers", 8))
    total = 0
    for year in years:
        slug = _slug_for(venue, year)
        if not slug:
            continue
        listing_url = _listing_url(venue, slug)
        resp = ctx.http.get(listing_url, ttl_hours=24)
        if resp.status == 404 or not resp.ok:
            log.debug("usenix: %s %s listing not available (HTTP %s)", venue.id, year, resp.status)
            continue
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(resp.text, "lxml")
        paths = set()
        for a in soup.select(f'a[href*="/conference/{slug}/presentation/"]'):
            href = (a.get("href") or "").split("#")[0]
            if href and href.startswith("/conference/"):
                paths.add(href)
        if not paths:
            continue
        event_date = _event_date(ctx, slug)
        log.info("usenix: %s %s -> %d paper pages (event %s)", venue.id, year, len(paths), event_date or "date unknown")
        jobs = [_make_page_job(ctx, venue, year, path, event_date) for path in sorted(paths)]
        papers = [p for p in fetch_many(jobs, ctx.http, workers=workers, logger=log) if p is not None]
        total += len(papers)
        for paper in papers:
            yield paper
    if total:
        log.info("usenix: %s -> %d papers total", venue.id, total)
    ctx.mark_source(venue.id, "usenix", papers=total)
