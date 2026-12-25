"""Command line interface: run / render / status / validate."""

from __future__ import annotations

import argparse
import logging
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from .config import load_settings, load_venues, resolve_base_url
from .pipeline import render, run
from .store import VenueStore, load_all


def _find_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    cwd = Path.cwd()
    if (cwd / "config" / "settings.yaml").exists():
        return cwd
    # fall back to the directory containing the package (repo root)
    return Path(__file__).resolve().parent.parent


def cmd_run(args) -> int:
    root = _find_root(args.root)
    venue_filter = args.venue.split(",") if args.venue else None
    source_filter = args.source.split(",") if args.source else None
    run(root, profile=args.profile, venue_filter=venue_filter, source_filter=source_filter,
        from_year=args.from_year, to_year=args.to_year, do_render=not args.no_render,
        do_enrich=not args.no_enrich, do_dedup=not args.no_dedup, verbose=args.verbose)
    return 0


def cmd_render(args) -> int:
    root = _find_root(args.root)
    render(root, verbose=args.verbose)
    print(f"feeds written to {root / 'docs' / 'feeds'}")
    return 0


def cmd_status(args) -> int:
    root = _find_root(args.root)
    settings = load_settings(root)
    venues = load_venues(root)
    stores = load_all(root / "data")
    total = 0
    print(f"{'venue':28s} {'kind':10s} {'papers':>7s} {'abstract':>9s} {'doi':>6s} {'pdf':>5s} {'years':>12s}")
    for v in venues:
        store = stores.get(v.id)
        papers = list(store.papers.values()) if store else []
        total += len(papers)
        years = [p.year for p in papers if p.year]
        yrange = f"{min(years)}-{max(years)}" if years else "-"
        print(f"{v.id:28s} {v.kind:10s} {len(papers):>7d} "
              f"{sum(1 for p in papers if p.abstract):>9d} "
              f"{sum(1 for p in papers if p.doi):>6d} "
              f"{sum(1 for p in papers if p.pdf_url):>5d} {yrange:>12s}")
    extra = set(stores) - {v.id for v in venues}
    for vid in sorted(extra):
        papers = list(stores[vid].papers.values())
        total += len(papers)
        print(f"{vid:28s} {'(extra)':10s} {len(papers):>7d}")
    print(f"{'TOTAL':28s} {'':10s} {total:>7d}")
    print(f"\nbase_url: {resolve_base_url(settings) or '(not set — feeds use relative/placeholder links)'}")
    return 0


def cmd_validate(args) -> int:
    root = _find_root(args.root)
    settings = load_settings(root)
    venues = load_venues(root)
    venue_ids = {v.id for v in venues}
    problems: list[str] = []
    warnings: list[str] = []

    # config consistency
    for v in venues:
        for label_key, target in (v.booktitle_map or {}).items():
            if target not in venue_ids:
                problems.append(f"venue {v.id}: booktitle_map '{label_key}' -> unknown venue '{target}'")
        if not (v.scraper or v.crossref or v.dblp_stream):
            problems.append(f"venue {v.id}: no source configured")

    # stores
    stores = load_all(root / "data")
    empty = [v.id for v in venues if not stores.get(v.id, VenueStore(v.id)).papers]
    if empty:
        warnings.append(f"venues with no papers: {', '.join(sorted(empty))}")

    # feeds parse
    feeds_dir = root / "docs" / "feeds"
    items_total = 0
    if not feeds_dir.exists():
        problems.append("docs/feeds does not exist — run `secrss render`")
    else:
        caps_main = int(settings.get("feeds.main_max_items", 300))
        caps_venue = int(settings.get("feeds.venue_max_items", 60))
        for path in sorted(feeds_dir.glob("*.xml")):
            try:
                tree = ET.parse(path)
            except ET.ParseError as exc:
                problems.append(f"{path.name}: XML parse error: {exc}")
                continue
            channel = tree.find("channel")
            if channel is None:
                problems.append(f"{path.name}: missing <channel>")
                continue
            items = channel.findall("item")
            items_total += len(items)
            vid = path.stem
            cap = caps_main if vid == "main" else caps_venue
            if len(items) > cap:
                problems.append(f"{path.name}: {len(items)} items exceeds cap {cap}")
            for item in items:
                if item.findtext("title") is None:
                    problems.append(f"{path.name}: item without title")
                if not item.findtext("link"):
                    problems.append(f"{path.name}: item without link ({item.findtext('title')})")
                if item.findtext("guid") is None:
                    problems.append(f"{path.name}: item without guid")
        for v in venues:
            if not (feeds_dir / f"{v.id}.xml").exists():
                problems.append(f"missing venue feed: {v.id}.xml")

    # leftover placeholder scan in rendered text
    for path in sorted(feeds_dir.glob("*.xml")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for marker in ("TODO", "XXX"):
            if marker in text:
                warnings.append(f"{path.name}: contains literal '{marker}'")
        if re.search(r"\bNaN\b", text):
            warnings.append(f"{path.name}: contains literal 'NaN'")
        # leftover LaTeX grouping braces in titles would indicate a cleaning bug
        if re.search(r"<title>[^<]*\{", text):
            warnings.append(f"{path.name}: title contains LaTeX braces")

    print(f"venues: {len(venues)}  stores: {len(stores)}  feed items: {items_total}")
    if warnings:
        print("\nwarnings:")
        for w in warnings:
            print(f"  - {w}")
    if problems:
        print("\nPROBLEMS:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("\nvalidation OK")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="secrss",
                                     description="Security research paper RSS aggregator")
    parser.add_argument("--root", help="project root (default: current directory)")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="fetch papers, dedup, enrich and render feeds")
    p_run.add_argument("--profile", default="default", help="default | bootstrap | sandbox")
    p_run.add_argument("--venue", help="comma-separated venue ids")
    p_run.add_argument("--source", help="comma-separated sources (scraper,crossref,dblp)")
    p_run.add_argument("--from-year", type=int)
    p_run.add_argument("--to-year", type=int)
    p_run.add_argument("--no-render", action="store_true")
    p_run.add_argument("--no-enrich", action="store_true")
    p_run.add_argument("--no-dedup", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_render = sub.add_parser("render", help="re-render feeds/site from the local archive")
    p_render.set_defaults(func=cmd_render)

    p_status = sub.add_parser("status", help="per-venue archive statistics")
    p_status.set_defaults(func=cmd_status)

    p_validate = sub.add_parser("validate", help="validate config, stores and rendered feeds")
    p_validate.set_defaults(func=cmd_validate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
