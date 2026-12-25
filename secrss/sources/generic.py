"""Generic config-driven scraper for additional official proceedings pages.

Lets you cover any official conference/workshop site without writing code.
Configure in venues.yaml:

    scraper:
      engine: generic
      publisher: "Example Society"
      listings:
        - url: "https://example.org/conf2026/papers"
          year: 2026
          item_selector: "li.paper"
          title_selector: "h3"
          link_selector: "a.detail-link"
          authors_selector: ".authors"
          abstract_selector: ".abstract"
          pdf_selector: 'a[href$=".pdf"]'
          date_text: "2026-06-15"      # optional, exact publication date

Selectors are CSS (BeautifulSoup). Relative links are resolved against the
listing URL. Every item becomes an individual paper record.
"""

from __future__ import annotations

import logging
from urllib.parse import urljoin

from ..bibtex import utc_now_iso
from ..models import Paper, make_paper_id
from ..normalize import build_date, clean_abstract, split_authors

log = logging.getLogger("secrss.generic")


def _sel_text(node, selector: str) -> str:
    if not node or not selector:
        return ""
    el = node.select_one(selector)
    return el.get_text(" ", strip=True) if el else ""


def _sel_attr(node, selector: str, attr: str, base_url: str) -> str:
    if not node or not selector:
        return ""
    el = node.select_one(selector)
    if el is None:
        return ""
    value = el.get(attr) or ""
    return urljoin(base_url, value)


def fetch_venue(venue, ctx):
    listings = venue.scraper.get("listings") or []
    if not listings:
        return
    total = 0
    for lst in listings:
        url = lst.get("url")
        if not url:
            continue
        resp = ctx.http.get(url, ttl_hours=24)
        if not resp.ok:
            log.warning("generic: %s listing HTTP %s", venue.id, resp.status)
            continue
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(resp.text, "lxml")
        items = soup.select(lst.get("item_selector", ""))
        year = lst.get("year") or ctx.current_year
        for item in items:
            title = clean_abstract(_sel_text(item, lst.get("title_selector", ""))) or item.get_text(" ", strip=True)
            if not title:
                continue
            link = _sel_attr(item, lst.get("link_selector", ""), "href", url)
            pdf = _sel_attr(item, lst.get("pdf_selector", ""), "href", url)
            authors = split_authors(_sel_text(item, lst.get("authors_selector", "")))
            abstract = clean_abstract(_sel_text(item, lst.get("abstract_selector", "")))
            date_text = (lst.get("date_text") or "").strip()
            if date_text:
                published, precision = build_date(*date_text.split("-"))
            else:
                published, precision = build_date(year)
            paper = Paper(
                id=make_paper_id("", venue.id, title),
                title=title,
                authors=authors,
                abstract=abstract,
                doi="",
                paper_url=link,
                publisher_url=link or url,
                pdf_url=pdf,
                venue_id=venue.id,
                venue_name=venue.name,
                venue_acronym=venue.acronym,
                venue_kind=venue.kind,
                year=int(year) if year else None,
                published=published,
                date_precision=precision,
                pub_type=venue.pub_type,
                publisher=venue.scraper.get("publisher") or venue.publisher,
                keywords=[],
                source="generic",
                sources=["generic"],
                first_seen=utc_now_iso(),
                updated_at=utc_now_iso(),
            )
            total += 1
            yield paper
    log.info("generic: %s -> %d papers", venue.id, total)
    ctx.mark_source(venue.id, "generic", papers=total)
