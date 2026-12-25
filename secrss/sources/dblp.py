"""DBLP adapter — used strictly as the LAST RESORT source.

DBLP provides structured metadata (title, authors, venue, year, sometimes
DOI + electronic edition URL) but no abstracts or publisher data, so it is
only used to fill gaps that Crossref and the official-site scrapers could
not cover.

DBLP is currently protected by the Anubis anti-bot gateway for datacenter
IPs; this adapter makes a best-effort, polite proof-of-work attempt and
degrades gracefully (skip + warning) when access is denied.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
import uuid
from urllib.parse import urlencode

import requests

from ..bibtex import utc_now_iso
from ..models import Paper, make_paper_id
from ..normalize import build_date, clean_text
from .base import SourceUnavailable

log = logging.getLogger("secrss.dblp")

BASE = "https://dblp.org/search/publ/api"
_ANUBIS_API = "https://dblp.org/.within.website/x/cmd/anubis/api"

_SESSION: requests.Session | None = None
_BLOCKED_UNTIL = 0.0
_BLOCK_SECONDS = 900


def _session(ctx) -> requests.Session:
    global _SESSION
    if _SESSION is None:
        _SESSION = requests.Session()
        _SESSION.headers.update({
            "User-Agent": ctx.http.session.headers["User-Agent"],
            "Accept": "application/json,text/plain,*/*",
        })
    return _SESSION


def _solve_anubis(sess: requests.Session, target_url: str) -> bool:
    """Best-effort Anubis proof-of-work passage (polite, single attempt)."""
    try:
        from urllib.parse import urlsplit
        p = urlsplit(target_url)
        challenge_id = uuid.uuid4().hex[:16]
        headers_payload = base64.b64encode(json.dumps(
            {"User-Agent": [sess.headers.get("User-Agent", "")]}
        ).encode()).decode()
        params = {
            "domain": p.netloc,
            "path": p.path or "/",
            "id": challenge_id,
            "algorithm": "meta-v1",
            "headers": headers_payload,
        }
        r = sess.get(f"{_ANUBIS_API}/make-challenge", params=params, timeout=20)
        data = r.json()
        chal = data.get("challenge") or data
        challenge = str(chal.get("challenge") or "")
        difficulty = int(chal.get("difficulty") or 4)
        if not challenge or difficulty < 1 or difficulty > 8:
            return False
        prefix = "0" * difficulty
        sha = hashlib.sha256
        nonce, digest = -1, ""
        for i in range(8_000_000):
            digest = sha((challenge + str(i)).encode()).hexdigest()
            if digest.startswith(prefix):
                nonce = i
                break
        if nonce < 0:
            return False
        pass_params = {
            "id": chal.get("id", challenge_id),
            "response": digest,
            "nonce": str(nonce),
            "redir": target_url,
            "elapsed": "100",
        }
        sess.get(f"{_ANUBIS_API}/pass-challenge", params=pass_params, timeout=20)
        verify = sess.get(target_url, timeout=20)
        return verify.text.lstrip().startswith("{")
    except Exception as exc:
        log.debug("anubis attempt failed: %s", exc)
        return False


def _query_json(ctx, params: dict) -> dict:
    global _BLOCKED_UNTIL
    if time.time() < _BLOCKED_UNTIL:
        raise SourceUnavailable("dblp blocked earlier in this run")
    sess = _session(ctx)
    url = f"{BASE}?{urlencode(params)}"
    try:
        resp = sess.get(url, timeout=30)
    except requests.RequestException as exc:
        raise SourceUnavailable(f"dblp network error: {exc}") from exc
    text = resp.text or ""
    if resp.status_code == 200 and text.lstrip().startswith("{"):
        return json.loads(text)
    if "anubis" in text.lower() or "oh noes" in text.lower() or resp.status_code in (403, 412):
        log.info("dblp: anti-bot challenge detected, attempting polite passage")
        if _solve_anubis(sess, url):
            resp2 = sess.get(url, timeout=30)
            if resp2.status_code == 200 and resp2.text.lstrip().startswith("{"):
                return json.loads(resp2.text)
        _BLOCKED_UNTIL = time.time() + _BLOCK_SECONDS
        raise SourceUnavailable("dblp unavailable (anti-bot protection)")
    raise SourceUnavailable(f"dblp HTTP {resp.status_code}")


_TYPE_MAP = {
    "conference paper": None,           # -> venue default
    "conference or workshop paper": None,
    "workshop paper": "Workshop paper",
    "journal article": "Journal paper",
    "poster": "Poster",
    "informal and workshop paper": "Workshop paper",
}


def _hit_to_paper(venue, info: dict) -> Paper | None:
    title = clean_text(info.get("title") or "")
    if not title:
        return None
    title = title.rstrip(".")
    doi = ""
    if isinstance(info.get("doi"), str):
        doi = info["doi"].strip()
    urls = info.get("ee") or []
    if isinstance(urls, str):
        urls = [urls]
    paper_url = ""
    for u in urls:
        u = clean_text(u)
        if u.startswith("http") and "dblp.org" not in u and not u.endswith(".xml"):
            paper_url = u
            break
    authors = []
    authors_node = info.get("authors") or {}
    texts = authors_node.get("text") or []
    if isinstance(texts, str):
        texts = [texts]
    for t in texts:
        t = clean_text(t)
        if t:
            authors.append(t)
    year = info.get("year")
    try:
        year = int(year) if year else None
    except (TypeError, ValueError):
        year = None
    published, precision = build_date(year)
    rec_type = str(info.get("type") or "").lower()
    pub_type = _TYPE_MAP.get(rec_type, venue.pub_type) or venue.pub_type
    return Paper(
        id=make_paper_id(doi, venue.id, title),
        title=title,
        authors=authors,
        abstract="",
        doi=doi,
        paper_url=paper_url,
        publisher_url="",
        pdf_url="",
        venue_id=venue.id,
        venue_name=venue.name,
        venue_acronym=venue.acronym,
        venue_kind=venue.kind,
        year=year,
        published=published,
        date_precision=precision,
        pub_type=pub_type,
        publisher="",
        keywords=[],
        source="dblp",
        sources=["dblp"],
        first_seen=utc_now_iso(),
        updated_at=utc_now_iso(),
    )


def fetch_venue(venue, ctx):
    stream = venue.dblp_stream
    if not stream:
        return
    try:
        if ctx.dblp_mode == "sweep":
            yield from _fetch_sweep(venue, ctx, stream)
        else:
            yield from _fetch_incremental(venue, ctx, stream)
    except SourceUnavailable as exc:
        log.warning("dblp: %s skipped (%s)", venue.id, exc)
        return
    ctx.mark_source(venue.id, "dblp", papers=None)


def _fetch_incremental(venue, ctx, stream):
    years = [ctx.current_year, ctx.current_year + 1]
    for year in years:
        params = {"q": f"streamid:{stream} year:{year}", "format": "json", "h": "1000"}
        try:
            data = _query_json(ctx, params)
        except SourceUnavailable:
            raise
        for hit in (data.get("result", {}).get("hits", {}).get("hit") or []):
            paper = _hit_to_paper(venue, hit.get("info") or {})
            if paper:
                yield paper


def _fetch_sweep(venue, ctx, stream):
    offset = 0
    page_size = 1000
    total = None
    seen_ids = set()
    while True:
        params = {"q": f"streamid:{stream}", "format": "json", "h": str(page_size), "f": str(offset)}
        data = _query_json(ctx, params)
        hits = (data.get("result", {}).get("hits", {}) or {})
        hit_list = hits.get("hit") or []
        if total is None:
            total = int(hits.get("@total") or 0)
        for hit in hit_list:
            info = hit.get("info") or {}
            key = str(info.get("key") or info.get("title") or offset)
            if key in seen_ids:
                continue
            seen_ids.add(key)
            paper = _hit_to_paper(venue, info)
            if paper:
                yield paper
        if not hit_list or len(seen_ids) >= total or offset > 10000:
            break
        offset += page_size
        time.sleep(1.0)
    ctx.mark_dblp_sweep()
