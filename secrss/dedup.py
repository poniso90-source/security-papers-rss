"""Deduplication and cross-source record merging."""

from __future__ import annotations

import logging
from .bibtex import build_bibtex, build_citation, utc_now_iso
from .models import LIST_UNION_FIELDS, Paper, SCALAR_FIELDS, source_rank
from .normalize import norm_doi, norm_title, date_precision_rank

log = logging.getLogger("secrss.dedup")


def _title_year_key(paper: Paper) -> str:
    nt = norm_title(paper.title)
    if not nt:
        return ""
    y = paper.year if paper.year else ""
    return f"{nt}|{y}"


def match_keys(paper: Paper) -> list[str]:
    keys = []
    d = norm_doi(paper.doi)
    if d:
        keys.append(f"doi:{d}")
    ty = _title_year_key(paper)
    if ty:
        keys.append(f"ty:{ty}")
    return keys


def _fuzzy_ratio(a: str, b: str) -> float:
    try:
        from rapidfuzz import fuzz
        return float(fuzz.ratio(a, b)) / 100.0
    except Exception:  # pragma: no cover - fallback
        import difflib
        return difflib.SequenceMatcher(None, a, b).ratio()


def merge_into(old: Paper, new: Paper) -> bool:
    """Merge `new` record into stored `old`; returns True if old changed.

    Field policy: better-ranked sources may fill or improve fields, but the
    discovery source of the first record is preserved in `source`, and all
    contributing sources are accumulated in `sources`.
    """
    changed = False
    orank, nrank = source_rank(old.source), source_rank(new.source)

    for fname in SCALAR_FIELDS:
        old_v = getattr(old, fname)
        new_v = getattr(new, fname)
        if not new_v:
            continue
        if not old_v:
            setattr(old, fname, new_v)
            changed = True
        elif fname == "published" or fname == "date_precision":
            continue  # handled below as a pair
        elif nrank < orank:
            setattr(old, fname, new_v)
            changed = True

    # Publication date: keep the highest precision available.
    if date_precision_rank(new.date_precision) > date_precision_rank(old.date_precision) and new.published:
        old.published, old.date_precision = new.published, new.date_precision
        changed = True

    if not old.year and new.year:
        old.year = new.year
        changed = True

    for fname in ("authors",):
        old_v = getattr(old, fname)
        new_v = getattr(new, fname)
        if new_v and (not old_v or nrank < orank):
            setattr(old, fname, list(new_v))
            changed = True

    for fname in LIST_UNION_FIELDS:
        merged = list(getattr(old, fname) or [])
        for item in getattr(new, fname) or []:
            if item and item not in merged:
                merged.append(item)
        if len(merged) > 8 and fname == "keywords":
            merged = merged[:8]
        if merged != (getattr(old, fname) or []):
            setattr(old, fname, merged)
            changed = True

    # venue metadata of the canonical record is authoritative: fill only,
    # never replace (protects against cross-source venue field drift).
    if not old.venue_id and new.venue_id:
        old.venue_id, old.venue_name, old.venue_acronym = new.venue_id, new.venue_name, new.venue_acronym
        old.venue_kind = new.venue_kind
        changed = True
    if not old.venue_name and new.venue_name:
        old.venue_name = new.venue_name
        changed = True
    if not old.venue_acronym and new.venue_acronym:
        old.venue_acronym = new.venue_acronym
        changed = True
    if not old.venue_note and new.venue_note:
        old.venue_note = new.venue_note
        changed = True

    if new.source and new.source not in (old.sources or []):
        old.sources = (old.sources or []) + [new.source]
        changed = True

    # Regenerate citation/bibtex when underlying data improved.
    if changed:
        old.updated_at = utc_now_iso()
        try:
            old.citation = build_citation(old)
            old.bibtex = build_bibtex(old)
        except Exception:  # pragma: no cover
            pass
    return changed


class MatchIndex:
    """Global lookup across ALL venue stores: DOI -> title+year -> fuzzy.

    Shared across reconcile calls within one run so that records already
    canonicalized into another venue (e.g. a VUSec paper merged into the
    USENIX Security store) are recognized instead of re-added.
    """

    def __init__(self, fuzzy_threshold: float = 0.93):
        self.fuzzy_threshold = fuzzy_threshold
        self.doi_index: dict[str, str] = {}
        self.title_index: dict[str, str] = {}
        self.year_titles: dict[int, list[tuple[str, str, str]]] = {}  # year -> [(norm_title, pid, venue)]
        self.pid_map: dict[str, Paper] = {}

    @classmethod
    def from_stores(cls, stores: dict[str, dict[str, Paper]], fuzzy_threshold: float = 0.93) -> "MatchIndex":
        idx = cls(fuzzy_threshold)
        for papers in stores.values():
            for pid, p in papers.items():
                idx.add(p, pid)
        return idx

    def add(self, paper: Paper, pid: str | None = None) -> None:
        pid = pid or paper.id
        d = norm_doi(paper.doi)
        if d:
            self.doi_index.setdefault(d, pid)
        ty = _title_year_key(paper)
        if ty:
            self.title_index.setdefault(ty, pid)
        if paper.title:
            self.year_titles.setdefault(paper.year or 0, []).append(
                (norm_title(paper.title), pid, paper.venue_id))
        self.pid_map[pid] = paper

    def find(self, paper: Paper, cross_venue_fuzzy: bool = True) -> Paper | None:
        d = norm_doi(paper.doi)
        if d and d in self.doi_index:
            return self.pid_map.get(self.doi_index[d])
        ty = _title_year_key(paper)
        if ty and ty in self.title_index:
            return self.pid_map.get(self.title_index[ty])
        nt = norm_title(paper.title)
        if not nt:
            return None
        cands = self.year_titles.get(paper.year or 0)
        if not cands:
            return None
        for other, pid, venue in cands:
            if venue != paper.venue_id and not cross_venue_fuzzy:
                continue
            if abs(len(other) - len(nt)) > max(len(other), len(nt)) * 0.2:
                continue
            if _fuzzy_ratio(nt, other) >= self.fuzzy_threshold:
                return self.pid_map.get(pid)
        return None


def reconcile(papers: dict[str, Paper], incoming: list[Paper], default_source: str = "",
              fuzzy_threshold: float = 0.93, index: "MatchIndex | None" = None,
              reconcile_cross_venue_fuzzy: bool = True) -> dict[str, int]:
    """Merge incoming papers into a per-venue store keyed by paper id.

    Matching: DOI first, then normalized title+year, then a fuzzy title
    comparison within the same year. When a shared `index` is passed, the
    lookup spans all venue stores, so records already canonicalized into
    another venue are merged instead of re-added. `reconcile_cross_venue_fuzzy`
    restricts fuzzy matching to same-venue candidates for regular venues;
    group venues (VUSec) may match across venues. Existing ids win so ids
    stay stable across runs.
    """
    stats = {"added": 0, "merged": 0, "skipped": 0}
    if index is None:
        index = MatchIndex(fuzzy_threshold)
        for pid, p in papers.items():
            index.add(p, pid)

    for np in incoming:
        if not np.title:
            stats["skipped"] += 1
            continue
        now = utc_now_iso()
        np.first_seen = np.first_seen or now
        np.updated_at = np.updated_at or now
        if not np.source and default_source:
            np.source = default_source
        if not np.sources and np.source:
            np.sources = [np.source]

        target = index.find(np, cross_venue_fuzzy=reconcile_cross_venue_fuzzy)

        if target is not None and target is not np:
            if merge_into(target, np):
                stats["merged"] += 1
            index.add(target)
        else:
            np.id = np.id or make_id(np)
            papers.setdefault(np.id, np)
            if np.id in papers and papers[np.id] is np:
                stats["added"] += 1
            index.add(np, np.id)
    return stats


def make_id(paper: Paper) -> str:
    from .models import make_paper_id
    return make_paper_id(paper.doi, paper.venue_id, paper.title)


def global_dedup(stores: dict[str, dict[str, Paper]], venue_order: list[str]) -> dict[str, int]:
    """Cross-venue dedup. Canonical record lives in the first venue (by
    venue_order) that holds it; group venues (e.g. VUSec) lose duplicates
    to recognized venues. Returns {"stats": ..., "touched": {venue ids}}."""
    stats = {"moved": 0, "merged_fields": 0}
    touched: set[str] = set()
    seen: dict[str, tuple[str, str]] = {}  # key -> (venue_id, pid)
    for vid in venue_order:
        papers = stores.get(vid)
        if not papers:
            continue
        to_remove: list[str] = []
        for pid, paper in papers.items():
            keys = match_keys(paper)
            canonical = None
            for k in keys:
                if k in seen:
                    canonical = seen[k]
                    break
            if canonical is None:
                for k in keys:
                    seen[k] = (vid, pid)
                continue
            cvid, cpid = canonical
            if cvid == vid and cpid == pid:
                continue
            cp = stores.get(cvid, {}).get(cpid)
            if cp is None:
                continue
            if merge_into(cp, paper):
                stats["merged_fields"] += 1
                touched.add(cvid)
            to_remove.append(pid)
            touched.add(vid)
        for pid in to_remove:
            papers.pop(pid, None)
            stats["moved"] += 1
    for vid, papers in stores.items():
        before = len(papers)
        _fuzzy_pass(papers, stats)
        if len(papers) != before:
            touched.add(vid)
    return {"stats": stats, "touched": touched}


def _fuzzy_pass(papers: dict[str, Paper], stats: dict) -> None:
    threshold = 0.93
    by_year: dict[int, list[str]] = {}
    for pid, p in papers.items():
        if p.title and not norm_doi(p.doi):
            by_year.setdefault(p.year or 0, []).append(pid)
    removed: set[str] = set()
    for year, pids in by_year.items():
        if len(pids) < 2:
            continue
        for i, a in enumerate(pids):
            if a in removed:
                continue
            pa = papers.get(a)
            if pa is None:
                continue
            na = norm_title(pa.title)
            for b in pids[i + 1:]:
                if b == a or b in removed or a in removed:
                    continue
                pb = papers.get(b)
                if pb is None:
                    continue
                nb = norm_title(pb.title)
                if not na or not nb:
                    continue
                if abs(len(na) - len(nb)) > max(len(na), len(nb)) * 0.2:
                    continue
                if _fuzzy_ratio(na, nb) >= threshold:
                    # keep the record with a paper_url/pdf, else the first
                    keep, drop = (a, b) if (pa.pdf_url or pa.paper_url) else (b, a)
                    if papers.get(drop) is None or papers.get(keep) is None:
                        continue
                    merge_into(papers[keep], papers[drop])
                    removed.add(drop)
    for pid in removed:
        papers.pop(pid, None)
    if removed:
        stats["moved"] += len(removed)
