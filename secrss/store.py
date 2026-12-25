"""Per-venue gzipped-JSON stores — the persistent archive of the project."""

from __future__ import annotations

import gzip
import json
import logging
from pathlib import Path

from .bibtex import utc_now_iso
from .models import Paper

log = logging.getLogger("secrss.store")


class VenueStore:
    """Papers of one venue, persisted as data/venues/<id>.json.gz."""

    def __init__(self, venue_id: str, papers: dict[str, Paper] | None = None):
        self.venue_id = venue_id
        self.papers: dict[str, Paper] = papers or {}

    @classmethod
    def load(cls, path: Path) -> "VenueStore":
        if not path.exists():
            return cls(path.stem.replace(".json", ""))
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                data = json.load(fh)
            papers = {pid: Paper.from_dict(rec) for pid, rec in data.get("papers", {}).items()}
            store = cls(data.get("venue_id", path.stem.replace(".json", "")), papers)
            return store
        except Exception as exc:  # corrupted store: keep going with empty
            log.error("failed to load store %s: %s", path, exc)
            return cls(path.stem.replace(".json", ""))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # updated_at derived from content so unchanged stores serialize identically
        timestamps = sorted((p.updated_at or "") for p in self.papers.values())
        payload = {
            "venue_id": self.venue_id,
            "updated_at": timestamps[-1] if timestamps else "",
            "paper_count": len(self.papers),
            "papers": {pid: p.to_dict() for pid, p in self.papers.items()},
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        # mtime=0 + no embedded filename -> deterministic bytes, so unchanged
        # stores produce no git churn
        with open(tmp, "wb") as raw_fh:
            with gzip.GzipFile(fileobj=raw_fh, filename="", mode="wb",
                               compresslevel=9, mtime=0) as gz:
                gz.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        tmp.replace(path)


def load_all(data_dir: Path) -> dict[str, VenueStore]:
    stores: dict[str, VenueStore] = {}
    vdir = data_dir / "venues"
    if vdir.exists():
        for path in sorted(vdir.glob("*.json.gz")):
            store = VenueStore.load(path)
            stores[store.venue_id] = store
    return stores


def save_all(stores: dict[str, VenueStore], data_dir: Path, only: set[str] | None = None) -> list[str]:
    vdir = data_dir / "venues"
    vdir.mkdir(parents=True, exist_ok=True)
    written = []
    for vid, store in sorted(stores.items()):
        if only is not None and vid not in only:
            continue
        path = vdir / f"{vid}.json.gz"
        store.save(path)
        written.append(str(path))
    return written


def write_index(data_dir: Path, stores: dict[str, VenueStore], venue_meta: dict[str, dict]) -> None:
    index = {"generated_at": utc_now_iso(), "venues": []}
    for vid, store in sorted(stores.items()):
        meta = venue_meta.get(vid, {})
        papers = list(store.papers.values())
        years = [p.year for p in papers if p.year]
        index["venues"].append({
            "id": vid,
            "name": meta.get("name", vid),
            "acronym": meta.get("acronym", ""),
            "kind": meta.get("kind", ""),
            "paper_count": len(papers),
            "min_year": min(years) if years else None,
            "max_year": max(years) if years else None,
            "with_abstract": sum(1 for p in papers if p.abstract),
            "with_doi": sum(1 for p in papers if p.doi),
            "with_pdf": sum(1 for p in papers if p.pdf_url),
        })
    path = data_dir / "index.json"
    path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
