"""NDSS Symposium official-site scraper (ndss-symposium.org).

Each edition's accepted-papers page links to individual paper pages that
contain the title, authors with affiliations, the abstract and a public PDF.
"""

from __future__ import annotations

import html as html_mod
import logging
from ..bibtex import utc_now_iso
from ..http import fetch_many
from ..models import Paper, make_paper_id
from ..normalize import build_date, clean_abstract, split_authors

log = logging.getLogger("secrss.ndss")

BASE = "https://www.ndss-symposium.org"


def _parse_paper_page(resp, venue, year: int, url: str) -> Paper | None:
    from bs4 import BeautifulSoup

    if not resp.ok:
        return None
    soup = BeautifulSoup(resp.text, "lxml")
    h1 = soup.find("h1")
    title = h1.get_text(" ", strip=True) if h1 else ""
    if not title:
        return None

    authors: list[str] = []
    abstract = ""
    paper_data = soup.select_one(".paper-data")
    if paper_data is not None:
        paras = [p.get_text(" ", strip=True) for p in paper_data.find_all("p")]
        # NDSS nests <p><strong><p>authors</p></strong></p>, producing the
        # author paragraph twice; drop consecutive duplicates.
        paras = [p for i, p in enumerate(paras) if p and (i == 0 or p != paras[i - 1])]
        paras = [p for p in paras if p]
        if paras:
            authors = split_authors(paras[0])
            abstract = clean_abstract(" ".join(paras[1:]))
    if not abstract:
        article = soup.select_one("article") or soup
        paras = [p.get_text(" ", strip=True) for p in article.find_all("p")]
        paras = [p for p in paras if len(p) > 120]
        if paras:
            abstract = clean_abstract(paras[0])

    pdf = ""
    for a in soup.select('a[href$=".pdf"]'):
        href = a.get("href") or ""
        if href.startswith("http") or href.startswith("/"):
            pdf = href if href.startswith("http") else BASE + href
            break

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
        publisher=venue.publisher or "NDSS Symposium",
        keywords=[],
        source="ndss",
        sources=["ndss"],
        first_seen=utc_now_iso(),
        updated_at=utc_now_iso(),
    )


def _make_page_job(ctx, venue, year, url):
    def job():
        resp = ctx.http.get(url, ttl_hours=720)
        return _parse_paper_page(resp, venue, year, url)
    return job


def fetch_venue(venue, ctx):
    years = ctx.scraper_years_for(venue)
    workers = int(ctx.settings.get("fetch.workers", 8))
    listing_template = venue.scraper.get("listing_template", "ndss{yyyy}/accepted-papers/")
    total = 0
    for year in years:
        listing_url = f"{BASE}/" + listing_template.format(yyyy=year)
        resp = ctx.http.get(listing_url, ttl_hours=24)
        if resp.status == 404 or not resp.ok:
            log.debug("ndss: %d listing not available (HTTP %s)", year, resp.status)
            continue
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(resp.text, "lxml")
        urls = []
        seen = set()
        for a in soup.select('a[href*="/ndss-paper/"]'):
            href = (a.get("href") or "").split("#")[0]
            if href.startswith(BASE) and "/ndss-paper/" in href and href not in seen:
                seen.add(href)
                urls.append(href)
        if not urls:
            continue
        log.info("ndss: %d -> %d paper pages", year, len(urls))
        jobs = [_make_page_job(ctx, venue, year, u) for u in sorted(urls)]
        papers = [p for p in fetch_many(jobs, ctx.http, workers=workers, logger=log) if p is not None]
        total += len(papers)
        for paper in papers:
            yield paper
    if total:
        log.info("ndss: -> %d papers total", total)
    ctx.mark_source(venue.id, "ndss", papers=total)
