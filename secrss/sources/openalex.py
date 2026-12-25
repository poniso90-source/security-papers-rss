"""OpenAlex enrichment — fills missing abstracts/keywords/PDF URLs by DOI.

OpenAlex is an enrichment source only: it never creates new paper records
and never replaces an existing discovery source. Runs politely with a mailto
parameter; gracefully degrades on rate limits.
"""

from __future__ import annotations

import json
import logging
import time

from ..bibtex import utc_now_iso
from ..models import Paper
from ..normalize import build_date, norm_doi

log = logging.getLogger("secrss.openalex")

BASE = "https://api.openalex.org/works/"
SELECT = ("doi,title,authorships,publication_date,abstract_inverted_index,"
          "topics,best_oa_location,open_access,type")


def _reconstruct_abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    try:
        positions = [(idx, word) for word, idxs in inv.items() for idx in idxs]
        positions.sort()
        return " ".join(w for _, w in positions)
    except Exception:
        return ""


def _enrich_one(ctx, paper: Paper) -> bool:
    doi = norm_doi(paper.doi)
    if not doi:
        return False
    params = {"select": SELECT}
    if ctx.contact_email:
        params["mailto"] = ctx.contact_email
    resp = ctx.http.get(f"{BASE}doi:{doi}", params=params, ttl_hours=720)
    if resp.status == 429:
        time.sleep(8)
        resp = ctx.http.get(f"{BASE}doi:{doi}", params=params, ttl_hours=720)
    if not resp.ok:
        return False
    try:
        data = json.loads(resp.text)
    except ValueError:
        return False
    changed = False
    abstract = paper.abstract or ""
    if not abstract:
        text = _reconstruct_abstract(data.get("abstract_inverted_index"))
        text = " ".join(text.split())
        if text:
            paper.abstract = text
            changed = True
    if not paper.keywords:
        kws = []
        for t in (data.get("topics") or [])[:4]:
            name = (t.get("display_name") or "").strip()
            if name:
                kws.append(name)
        if kws:
            paper.keywords = kws[:4]
            changed = True
    if not paper.pdf_url:
        oa = data.get("best_oa_location") or {}
        pdf = (oa.get("pdf_url") or "").strip()
        if pdf:
            paper.pdf_url = pdf
            changed = True
    if (paper.date_precision or "") in ("", "year"):
        pub_date = (data.get("publication_date") or "").strip()
        if pub_date:
            parts = pub_date.split("-")
            published, precision = build_date(parts[0], parts[1] if len(parts) > 1 else None,
                                              parts[2] if len(parts) > 2 else None)
            if precision in ("day", "month") and (not paper.published or
                                                  (paper.date_precision or "") == "year"):
                paper.published, paper.date_precision = published, precision
                changed = True
    if changed:
        paper.updated_at = utc_now_iso()
        if "openalex" not in (paper.sources or []):
            paper.sources = (paper.sources or []) + ["openalex"]
    return changed


def enrich_papers(papers: list[Paper], ctx, limit: int) -> tuple[int, set]:
    """Enrich records that have a DOI but no abstract.

    Returns (changed_count, {venue ids touched}) so the pipeline only
    re-persists stores that actually changed.
    """
    candidates = []
    seen = set()
    min_year = int(ctx.settings.get("sources.openalex.min_year", 2020))
    for p in papers:
        doi = norm_doi(p.doi)
        if not doi or doi in seen or p.abstract or not p.year or p.year < min_year:
            continue
        seen.add(doi)
        candidates.append(p)
    if not candidates:
        return 0, set()
    candidates = candidates[:limit]
    changed = 0
    touched: set[str] = set()
    consecutive_fail = 0
    log.info("openalex: enriching up to %d records missing abstracts", len(candidates))
    for p in candidates:
        try:
            ok = _enrich_one(ctx, p)
        except Exception as exc:
            log.debug("openalex: enrich failed for %s: %s", p.id, exc)
            ok = False
        if ok:
            changed += 1
            touched.add(p.venue_id)
            consecutive_fail = 0
        else:
            consecutive_fail += 1
        if consecutive_fail >= 25:
            log.warning("openalex: too many failures (rate limit?), stopping enrichment for this run")
            break
    log.info("openalex: enriched %d records", changed)
    return changed, touched
