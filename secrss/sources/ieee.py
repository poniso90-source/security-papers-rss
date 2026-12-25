"""Optional IEEE Xplore metadata adapter (requires IEEE_API_KEY env var).

EXPERIMENTAL: IEEE proceedings metadata is already covered through Crossref
in the default configuration. Enable this adapter only if you have an IEEE
Xplore API key and want extra Xplore-side metadata (publication dates, Xplore
document URLs) for venues that declare an `ieee_punumber` in venues.yaml.
"""

from __future__ import annotations

import json
import logging
import os

from ..bibtex import utc_now_iso
from ..models import Paper, make_paper_id
from ..normalize import build_date, clean_abstract, doi_url, norm_doi

log = logging.getLogger("secrss.ieee")

BASE = "https://ieeexploreapi.ieee.org/api/v1/search/articles"


def fetch_venue(venue, ctx):
    api_key = os.environ.get("IEEE_API_KEY", "").strip()
    punumber = (venue.extra or {}).get("ieee_punumber")
    if not api_key:
        log.debug("ieee: IEEE_API_KEY not set; skipping %s", venue.id)
        return
    if not punumber:
        return
    params = {
        "apikey": api_key,
        "punumber": str(punumber),
        "max_records": "200",
        "sort_field": "publication_date",
        "sort_order": "desc",
    }
    resp = ctx.http.get(BASE, params=params, ttl_hours=24, use_cache=False)
    if not resp.ok:
        log.warning("ieee: %s HTTP %s (check API key/quota)", venue.id, resp.status)
        return
    try:
        data = json.loads(resp.text)
    except ValueError:
        return
    count = 0
    for rec in data.get("articles") or []:
        title = clean_abstract(rec.get("title") or "")
        if not title:
            continue
        doi = norm_doi(rec.get("doi"))
        y, m, d = (rec.get("publication_date") or "").split("-") + [None, None]
        published, precision = build_date(y, m, d)
        authors = []
        for a in rec.get("authors", {}).get("authors") or []:
            name = (a.get("full_name") or "").strip()
            if name:
                authors.append(name)
        paper = Paper(
            id=make_paper_id(doi, venue.id, title),
            title=title,
            authors=authors,
            abstract=clean_abstract(rec.get("abstract") or ""),
            doi=doi,
            paper_url=clean_abstract(rec.get("html_url") or "") or doi_url(doi),
            publisher_url=doi_url(doi),
            pdf_url="",
            venue_id=venue.id,
            venue_name=venue.name,
            venue_acronym=venue.acronym,
            venue_kind=venue.kind,
            year=int(y) if y and str(y).isdigit() else None,
            published=published,
            date_precision=precision,
            pub_type=venue.pub_type,
            publisher=venue.publisher or "IEEE",
            keywords=[],
            source="ieee",
            sources=["ieee"],
            first_seen=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        count += 1
        yield paper
    log.info("ieee: %s -> %d records", venue.id, count)
    ctx.mark_source(venue.id, "ieee", papers=count)
