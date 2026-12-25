"""Pipeline orchestration: discovery -> reconcile -> dedup -> enrich -> render."""

from __future__ import annotations

import json
import logging
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .bibtex import build_bibtex, build_citation, utc_now_iso
from .config import (Venue, compute_scraper_years, load_settings, load_venues,
                     profile_settings, resolve_base_url, resolve_contact_email)
from .dedup import MatchIndex, global_dedup, reconcile
from .http import HttpClient
from .site import write_site
from .sources import SOURCE_PRIORITY, fetch_source
from .sources import dblp as dblp_mod
from .sources import openalex as openalex_mod
from .store import VenueStore, load_all, save_all, write_index

log = logging.getLogger("secrss")

STATE_FILE = "state/state.json"


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )


class RunContext:
    def __init__(self, settings, venues: list[Venue], profile_name: str,
                 http: HttpClient, state: dict, from_year=None, to_year=None):
        self.settings = settings
        self.venues = venues
        self.venues_by_id = {v.id: v for v in venues}
        self.profile_name = profile_name
        self.profile = profile_settings(settings, profile_name)
        self.http = http
        self.state = state
        self.contact_email = resolve_contact_email(settings)
        self.current_year = datetime.now(timezone.utc).year
        self.dblp_mode = str(self.profile.get("dblp_mode", "incremental"))
        self._from_year = from_year
        self._to_year = to_year
        self.source_stats: dict[tuple[str, str], dict] = {}
        self.dblp_sweep_done = False

    # ---- callbacks used by sources ----
    def mark_source(self, venue_id: str, source: str, papers=None) -> None:
        rec = self.source_stats.setdefault((venue_id, source), {})
        if papers is not None:
            rec["papers"] = papers

    def mark_dblp_sweep(self) -> None:
        self.dblp_sweep_done = True

    def scraper_years_for(self, venue: Venue) -> list[int]:
        spec = self.profile.get("scraper_years", "current")
        if spec == "venue_start":
            start = int(venue.scraper.get("start_year", self.current_year - 5))
            years = list(range(start, self.current_year + 2))
        else:
            years = compute_scraper_years(spec, self.current_year)
            if years == "current":
                years = [self.current_year, self.current_year + 1]
        years = [int(y) for y in years if int(y) <= self.current_year + 1]
        if self._from_year:
            years = [y for y in years if y >= int(self._from_year)]
        if self._to_year:
            years = [y for y in years if y <= int(self._to_year)]
        return sorted(set(years))

    def crossref_from_date(self, venue: Venue) -> str:
        base_year = int(self.profile.get("crossref_from_year", 2015))
        start_year = venue.crossref.get("start_year")
        if start_year:
            base_year = max(base_year, int(start_year))
        full = bool(self.profile.get("crossref_full"))
        last = (self.state.get("last_crossref_run") or "") if not full else ""
        if last:
            try:
                dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
                return (dt - timedelta(days=14)).date().isoformat()
            except ValueError:
                pass
        return f"{base_year}-01-01"


def load_state(root: Path) -> dict:
    path = root / STATE_FILE
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            log.warning("state file corrupted; starting fresh")
    return {}


def save_state(root: Path, state: dict) -> None:
    path = root / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    history = state.get("runs", [])
    history.append({"ts": utc_now_iso(), "venues": state.get("_last_venue_count", 0),
                    "new": state.get("_last_new_count", 0)})
    state["runs"] = history[-30:]
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _finalize_paper_fields(stores: dict[str, VenueStore], touched: set[str]) -> set[str]:
    """Final pass over ALL records: strip LaTeX grouping braces from titles
    (BibTeX-style acronyms from publisher pages) and (re)generate citation +
    BibTeX from the actual record data. Returns venues whose data changed."""
    changed: set[str] = set()
    for vid, store in stores.items():
        for p in store.papers.values():
            before = (p.title, p.citation, p.bibtex)
            if p.title and ("{" in p.title or "}" in p.title):
                cleaned = p.title.replace("{", "").replace("}", "").strip()
                if cleaned:
                    p.title = cleaned
            p.citation = build_citation(p)
            p.bibtex = build_bibtex(p)
            if (p.title, p.citation, p.bibtex) != before:
                changed.add(vid)
    return changed


def run(root: Path, profile: str = "default", venue_filter=None, source_filter=None,
        from_year=None, to_year=None, do_render=True, do_enrich=True, do_dedup=True,
        verbose=False) -> dict:
    setup_logging(verbose)
    t_start = time.time()
    settings = load_settings(root)
    venues = load_venues(root)
    if venue_filter:
        wanted = {v.strip() for v in venue_filter if v.strip()}
        venues = [v for v in venues if v.id in wanted]
        if not venues:
            raise SystemExit("no venue matched --venue filter")
    base_url = resolve_base_url(settings)
    state = load_state(root)
    http = HttpClient(settings, contact_email=resolve_contact_email(settings))
    ctx = RunContext(settings, venues, profile, http, state, from_year, to_year)

    log.info("run: profile=%s base_url=%s venues=%d", profile, base_url or "(relative)", len(venues))

    stores = load_all(root / "data")
    for v in venues:
        stores.setdefault(v.id, VenueStore(v.id))

    # ---------------- discovery ----------------
    papers_by_venue: dict[str, list] = defaultdict(list)
    errors: list[str] = []
    dblp_unavailable = False
    for venue in venues:
        chain = [s for s in SOURCE_PRIORITY if _venue_has_source(venue, s)]
        if source_filter:
            wanted = {s.strip() for s in source_filter if s.strip()}
            chain = [s for s in chain if s in wanted]
        for source in chain:
            if source == "dblp" and dblp_unavailable:
                continue
            t0 = time.time()
            count = 0
            try:
                for paper in fetch_source(source, venue, ctx):
                    target = paper.venue_id or venue.id
                    papers_by_venue[target].append(paper)
                    count += 1
                log.info("source %s/%s: %d papers in %.1fs",
                         source, venue.id, count, time.time() - t0)
                ctx.mark_source(venue.id, source, papers=count)
            except dblp_mod.SourceUnavailable as exc:
                dblp_unavailable = True
                log.warning("source dblp/%s: unavailable -> %s", venue.id, exc)
            except Exception as exc:  # keep the run alive
                log.error("source %s/%s failed: %s", source, venue.id, exc, exc_info=verbose)
                errors.append(f"{source}/{venue.id}: {exc}")

    # ---------------- reconcile into stores ----------------
    reconcile_touched: set[str] = set()
    added_total = 0
    fuzzy_threshold = float(settings.get("sources.dedup_fuzzy_threshold", 0.93))
    match_index = MatchIndex.from_stores({vid: s.papers for vid, s in stores.items()}, fuzzy_threshold)
    for vid, papers in papers_by_venue.items():
        if vid not in stores:
            stores[vid] = VenueStore(vid)
        stats = reconcile(stores[vid].papers, papers, fuzzy_threshold=fuzzy_threshold,
                          index=match_index,
                          reconcile_cross_venue_fuzzy=(venue.kind == "group"))
        if stats["added"] or stats["merged"]:
            reconcile_touched.add(vid)
        added_total += stats["added"]
    log.info("reconcile: +%d new papers across %d venues", added_total, len(papers_by_venue))

    # ---------------- cross-venue dedup ----------------
    dedup_touched: set[str] = set()
    if do_dedup:
        order = [v.id for v in load_venues(root)]  # config order; group venues last
        order += [vid for vid in stores if vid not in order]
        result = global_dedup({vid: s.papers for vid, s in stores.items()}, order)
        dedup_touched = result["touched"]
        log.info("dedup: moved/merged %d duplicates", result["stats"]["moved"])
        del result

    # ---------------- enrichment ----------------
    enrich_touched: set[str] = set()
    if do_enrich and str(settings.get("sources.openalex.enabled", "true")).lower() != "false":
        limit = int(ctx.profile.get("openalex_max_per_run",
                                    settings.get("sources.openalex.max_per_run", 1200)))
        all_papers = [p for s in stores.values() for p in s.papers.values()]
        try:
            _, enrich_touched = openalex_mod.enrich_papers(all_papers, ctx, limit)
        except Exception as exc:
            log.warning("openalex enrichment aborted: %s", exc)

    # ---------------- finalize + persist ----------------
    touched = reconcile_touched | dedup_touched | enrich_touched
    touched |= _finalize_paper_fields(stores, touched)
    written = save_all(stores, root / "data", only=touched)
    log.info("persisted %d changed venue stores", len(written))
    write_index(root / "data", stores, {v.id: {"name": v.name, "acronym": v.acronym, "kind": v.kind} for v in load_venues(root)})

    state["last_run"] = utc_now_iso()
    if ctx.dblp_sweep_done:
        state["dblp_last_sweep"] = utc_now_iso()
    if any(k[1] == "crossref" and ctx.source_stats.get(k, {}).get("papers") for k in ctx.source_stats):
        state["last_crossref_run"] = utc_now_iso()
    state["_last_venue_count"] = len(stores)
    state["_last_new_count"] = added_total
    save_state(root, state)

    # ---------------- render ----------------
    summary = {"new_papers": added_total, "venues": len(stores), "errors": errors}
    if do_render:
        summary["site"] = render(root, verbose=verbose)

    total_papers = sum(len(s.papers) for s in stores.values())
    log.info("done in %.1fs: %d papers total, +%d new, %d errors",
             time.time() - t_start, total_papers, added_total, len(errors))
    return summary


def _venue_has_source(venue: Venue, source: str) -> bool:
    if source == "scraper":
        return bool(venue.scraper)
    if source == "crossref":
        return bool(venue.crossref)
    if source == "dblp":
        return bool(venue.dblp_stream)
    return False


def render(root: Path, verbose=False) -> dict:
    setup_logging(verbose)
    settings = load_settings(root)
    venues = load_venues(root)
    stores = load_all(root / "data")
    for v in venues:
        stores.setdefault(v.id, VenueStore(v.id))
    base_url = resolve_base_url(settings)
    caps = {
        "main": int(settings.get("feeds.main_max_items", 300)),
        "venue": int(settings.get("feeds.venue_max_items", 60)),
    }
    from .feeds import channel_desc_for, channel_title_for, feed_url, render_feed

    out = root / "docs" / "feeds"
    out.mkdir(parents=True, exist_ok=True)
    all_papers = [p for s in stores.values() for p in s.papers.values()]
    by_venue: dict[str, list] = defaultdict(list)
    for p in all_papers:
        by_venue[p.venue_id].append(p)

    main_desc = ("Individual research papers from security conferences and workshops "
                 "(S&P, USENIX Security, CCS, NDSS, ESORICS, ACSAC, RAID, PETS, EuroS&P, ...), "
                 "systems and software engineering venues (SOSP, OSDI, ATC, EuroSys, ASPLOS, "
                 "ISCA, MICRO, PLDI, POPL, OOPSLA, ICSE, FSE, ASE, ISSTA, SANER, MSR, ...), "
                 "co-located workshops, and groups like VUSec. One item per paper.")
    main_xml = render_feed(
        "Security Research Papers — All Venues",
        base_url or "https://github.com/security-papers-rss/security-papers-rss",
        main_desc, all_papers, feed_url(base_url, "main"), caps["main"])
    (out / "main.xml").write_text(main_xml, encoding="utf-8")

    for v in venues:
        xml = render_feed(
            channel_title_for(v), base_url or "https://github.com/security-papers-rss/security-papers-rss",
            channel_desc_for(v), by_venue.get(v.id, []), feed_url(base_url, v.id), caps["venue"])
        (out / f"{v.id}.xml").write_text(xml, encoding="utf-8")

    site_info = write_site(root / "docs", venues, stores, base_url, caps, settings)
    log.info("render: %d feeds (main=%d items capped %d), %d papers in archive",
             1 + len(venues), min(len(all_papers), caps["main"]), caps["main"], len(all_papers))
    return site_info
