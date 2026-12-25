"""GitHub Pages site: index.html listing all feeds, feeds.json, feeds.opml."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone

from .bibtex import utc_now_iso


def _feed_infos(venues, stores, base_url: str, main_count: int, caps: dict) -> list[dict]:
    infos = [{
        "id": "main",
        "name": "All venues — comprehensive feed",
        "acronym": "ALL",
        "kind": "main",
        "url": f"{base_url}feeds/main.xml",
        "paper_count": main_count,
        "cap": caps.get("main"),
    }]
    for v in venues:
        store = stores.get(v.id)
        count = len(store.papers) if store else 0
        infos.append({
            "id": v.id,
            "name": v.name,
            "acronym": v.acronym,
            "kind": v.kind,
            "url": f"{base_url}feeds/{v.id}.xml",
            "paper_count": count,
            "cap": caps.get("venue"),
        })
    return infos


def write_site(out_dir, venues, stores, base_url: str, caps: dict, settings) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ".nojekyll").touch()
    feeds_dir = out_dir / "feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)

    all_papers = [p for s in stores.values() for p in s.papers.values()]
    generated = utc_now_iso()
    infos = _feed_infos(venues, stores, base_url, len(all_papers), caps)

    feeds_json = {
        "generated_at": generated,
        "base_url": base_url,
        "main_feed": f"{base_url}feeds/main.xml",
        "opml": f"{base_url}feeds.opml",
        "feeds": infos,
    }
    (out_dir / "feeds.json").write_text(json.dumps(feeds_json, ensure_ascii=False, indent=2), encoding="utf-8")

    # OPML (absolute URLs required by readers)
    now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    opml = ['<?xml version="1.0" encoding="UTF-8"?>', '<opml version="2.0">', "  <head>",
            f"    <title>Security Research Papers — all feeds</title>",
            f"    <dateCreated>{now}</dateCreated>", "  </head>", "  <body>"]
    for info in infos:
        label = html.escape(info["name"])
        opml.append(f'    <outline text="{label}" type="rss" htmlUrl="{html.escape(base_url)}" xmlUrl="{html.escape(info["url"])}"/>')
    opml += ["  </body>", "</opml>", ""]
    (out_dir / "feeds.opml").write_text("\n".join(opml), encoding="utf-8")

    # index.html
    conf = [i for i in infos if i["kind"] == "conference"]
    wkshp = [i for i in infos if i["kind"] == "workshop"]
    group = [i for i in infos if i["kind"] == "group"]
    main = infos[0]

    def rel(url: str) -> str:
        if base_url and url.startswith(base_url):
            return url[len(base_url):]
        return url

    def rows(items):
        out = []
        for i in sorted(items, key=lambda x: x["acronym"].lower()):
            cap_note = f" (newest {i['cap']} in feed)" if i.get("cap") and i["paper_count"] > i["cap"] else ""
            out.append(
                f'<li><strong>{html.escape(i["acronym"])}</strong> — {html.escape(i["name"])} '
                f'<span class="count">[{i["paper_count"]} papers{cap_note}]</span> '
                f'<a href="{html.escape(rel(i["url"]))}">RSS</a></li>')
        return "\n".join(out)

    main_rel = rel(main["url"])
    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Security Research Papers — RSS Feeds</title>
<style>
  body {{ font-family: -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
         max-width: 900px; margin: 0 auto; padding: 2rem 1rem; color: #1a1a2e; line-height: 1.5; }}
  h1 {{ border-bottom: 3px solid #6c5ce7; padding-bottom: .4rem; }}
  h2 {{ margin-top: 2rem; color: #4834d4; }}
  .count {{ color: #666; font-size: .9em; }}
  code {{ background: #f1f2f6; padding: .15rem .4rem; border-radius: 4px; }}
  .box {{ background: #f1f2f6; border-left: 4px solid #6c5ce7; padding: .8rem 1rem; margin: 1rem 0; }}
  ul {{ list-style: square; }}
  a {{ color: #4834d4; }}
  footer {{ margin-top: 3rem; color: #888; font-size: .85em; }}
</style>
</head>
<body>
<h1>Security Research Papers — RSS Feeds</h1>
<p>Aggregated, deduplicated <strong>individual research papers</strong> from major security
conferences and workshops (IEEE S&amp;P, USENIX Security, ACM CCS, NDSS, ESORICS, ACSAC, RAID, PETS,
EuroS&amp;P and more), systems and software engineering venues (SOSP, OSDI, ATC, EuroSys, ASPLOS,
ISCA, MICRO, PLDI, POPL, OOPSLA, ICSE, FSE, ASE, ISSTA, SANER, MSR and more), co-located workshops,
and research groups such as VUSec — with their actual conference/workshop preserved.</p>

<div class="box">
<p><strong>Main feed (all venues):</strong> <a href="{main_rel}">{main_rel}</a>
<span class="count">[{main["paper_count"]} papers, newest {main["cap"]} in feed]</span></p>
<p>Add this single URL to your RSS reader (e.g. Amin's Feed). Everything is standard RSS 2.0.</p>
<p><strong>Import every per-venue feed at once:</strong> <a href="feeds.opml">feeds.opml</a></p>
</div>

<h2>Conferences ({len(conf)})</h2>
<ul>
{rows(conf)}
</ul>

<h2>Workshops ({len(wkshp)})</h2>
<ul>
{rows(wkshp)}
</ul>

<h2>Research groups ({len(group)})</h2>
<ul>
{rows(group)}
</ul>

<h2>How it works</h2>
<p>Papers are discovered from official sources in priority order: official conference/workshop
websites (USENIX, NDSS, VUSec), publisher-registered Crossref metadata (ACM, IEEE, Springer),
OpenAlex enrichment for missing abstracts, and DBLP strictly as a last resort. Records are
deduplicated by DOI and normalized title, so a paper appears exactly once. New papers are picked up
automatically by a scheduled GitHub Actions run; feeds always show the most recent items and the
full archive stays in the repository data store.</p>

<footer>Generated {generated} &#183; <a href="feeds.json">feeds.json</a> &#183; machine-readable feed index</footer>
</body>
</html>
"""
    (out_dir / "index.html").write_text(html_doc, encoding="utf-8")
    return {"feeds": len(infos), "papers": len(all_papers), "generated": generated}
