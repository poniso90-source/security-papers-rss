"""RSS 2.0 feed rendering.

Standard RSS 2.0 with the Dublin Core, Content, PRISM (DOI), Atom and a
project namespace, so ordinary readers (including Amin's Feed) can consume
every field. Items are individual papers only.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from . import __version__
from .normalize import doi_url, norm_title, parse_iso_date

log = logging.getLogger("secrss.feeds")

GENERATOR = f"secrss {__version__} (https://github.com/security-papers-rss/security-papers-rss)"


def _esc(text: str) -> str:
    return escape(str(text or ""))


def _attr(text: str) -> str:
    return quoteattr(str(text or ""))


def date_sort_key(paper):
    y, m, d = parse_iso_date(paper.published)
    if not y:
        y = paper.year or 0
    return (y, m or 0, d or 0, norm_title(paper.title))


def rfc822_pubdate(paper) -> str:
    """RFC-822 date when month precision is known; '' otherwise.

    Month-precision records are published with the first day of that month
    (conventional, documented); year-precision records carry no pubDate and
    expose the year via <sec:year> and <dc:date> instead.
    """
    y, m, d = parse_iso_date(paper.published)
    if not y or not m:
        return ""
    try:
        dt = datetime(y, m, d or 1, 12, 0, 0, tzinfo=timezone.utc)
    except ValueError:
        return ""
    return format_datetime(dt)


def _description(paper) -> str:
    if paper.abstract:
        return paper.abstract
    parts = []
    if paper.authors:
        parts.append("Authors: " + ", ".join(paper.authors[:12]))
    venue = " — ".join(x for x in [
        paper.venue_name or paper.venue_acronym,
        str(paper.year) if paper.year else "",
        paper.pub_type,
        paper.publisher,
    ] if x)
    if venue:
        parts.append(venue)
    if paper.venue_note and not paper.venue_name:
        parts.append("Published in: " + paper.venue_note)
    parts.append("(Abstract not available from the discovery source.)")
    return "\n".join(parts)


def _content_html(paper) -> str:
    blocks = []
    if paper.abstract:
        blocks.append(f"<p>{_esc(paper.abstract)}</p>")
    meta_bits = []
    if paper.authors:
        meta_bits.append(f"<strong>Authors:</strong> {_esc(', '.join(paper.authors))}")
    venue_label = paper.venue_name or paper.venue_acronym
    if paper.venue_acronym and paper.venue_acronym not in venue_label:
        venue_label = f"{venue_label} ({paper.venue_acronym})"
    if venue_label:
        bits = [venue_label]
        if paper.year:
            bits.append(str(paper.year))
        if paper.pub_type:
            bits.append(paper.pub_type)
        meta_bits.append("<strong>Venue:</strong> " + _esc(", ".join(bits)))
    if paper.publisher:
        meta_bits.append(f"<strong>Publisher:</strong> {_esc(paper.publisher)}")
    if paper.venue_note:
        meta_bits.append(f"<strong>Published in:</strong> {_esc(paper.venue_note)}")
    if paper.keywords:
        meta_bits.append(f"<strong>Keywords:</strong> {_esc(', '.join(paper.keywords))}")
    if meta_bits:
        blocks.append("<p>" + "<br/>".join(meta_bits) + "</p>")
    links = []
    if paper.doi:
        links.append(f'<a href="{_esc(doi_url(paper.doi))}">DOI {_esc(paper.doi)}</a>')
    if paper.publisher_url and paper.publisher_url != doi_url(paper.doi):
        links.append(f'<a href="{_esc(paper.publisher_url)}">Publisher page</a>')
    if paper.pdf_url:
        links.append(f'<a href="{_esc(paper.pdf_url)}">PDF</a>')
    if paper.paper_url and paper.paper_url not in {doi_url(paper.doi), paper.publisher_url}:
        links.append(f'<a href="{_esc(paper.paper_url)}">Paper page</a>')
    if links:
        blocks.append("<p>" + " &#183; ".join(links) + "</p>")
    return "\n".join(blocks)


def _guid(paper) -> tuple[str, str]:
    for url in (paper.paper_url, doi_url(paper.doi), paper.publisher_url, paper.pdf_url):
        if url and url.startswith("http"):
            return url, "true"
    return f"urn:secrss:{paper.id}", "false"


def render_item(paper) -> str:
    title = paper.title or "Untitled"
    guid, is_permalink = _guid(paper)
    link = paper.paper_url or doi_url(paper.doi) or paper.publisher_url or paper.pdf_url or guid
    lines = ["    <item>"]
    lines.append(f"      <title>{_esc(title)}</title>")
    lines.append(f"      <link>{_esc(link)}</link>")
    lines.append(f"      <guid isPermaLink={_attr(is_permalink)}>{_esc(guid)}</guid>")
    pubdate = rfc822_pubdate(paper)
    if pubdate:
        lines.append(f"      <pubDate>{pubdate}</pubDate>")
    if paper.published:
        lines.append(f"      <dc:date>{_esc(paper.published)}</dc:date>")
    for author in (paper.authors or [])[:50]:
        lines.append(f"      <dc:creator>{_esc(author)}</dc:creator>")
    if paper.venue_name:
        lines.append(f"      <category>{_esc(paper.venue_name)}</category>")
    for kw in (paper.keywords or [])[:6]:
        lines.append(f'      <category domain={_attr("keywords")}>{_esc(kw)}</category>')
    lines.append(f"      <description>{_esc(_description(paper))}</description>")
    lines.append("      <content:encoded><![CDATA[" + _content_html(paper).replace("]]>", "]]&gt;") + "]]></content:encoded>")
    if paper.doi:
        lines.append(f"      <prism:doi>{_esc(paper.doi)}</prism:doi>")
    if paper.venue_name:
        lines.append(f"      <sec:venue>{_esc(paper.venue_name)}</sec:venue>")
    if paper.venue_acronym:
        lines.append(f"      <sec:acronym>{_esc(paper.venue_acronym)}</sec:acronym>")
    if paper.year:
        lines.append(f"      <sec:year>{paper.year}</sec:year>")
    if paper.pub_type:
        lines.append(f"      <sec:type>{_esc(paper.pub_type)}</sec:type>")
    if paper.publisher:
        lines.append(f"      <sec:publisher>{_esc(paper.publisher)}</sec:publisher>")
    if paper.pdf_url:
        lines.append(f"      <sec:pdf>{_esc(paper.pdf_url)}</sec:pdf>")
    if paper.source:
        lines.append(f"      <sec:source>{_esc(paper.source)}</sec:source>")
    lines.append("    </item>")
    return "\n".join(lines)


def render_feed(channel_title: str, channel_link: str, channel_description: str,
                papers, self_url: str, limit: int | None = None) -> str:
    papers = sorted(papers, key=date_sort_key, reverse=True)
    if limit is not None:
        papers = papers[:limit]
    build = format_datetime(datetime.now(timezone.utc))
    head = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:content="http://purl.org/rss/1.0/modules/content/" '
        'xmlns:prism="http://prismstandard.org/namespaces/basic/2.0/" '
        'xmlns:sec="https://sec-papers-rss.github.io/ns/1.0/" '
        'xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "  <channel>\n"
        f"    <title>{_esc(channel_title)}</title>\n"
        f"    <link>{_esc(channel_link)}</link>\n"
        f"    <description>{_esc(channel_description)}</description>\n"
        "    <language>en-us</language>\n"
        f"    <lastBuildDate>{build}</lastBuildDate>\n"
        f"    <generator>{_esc(GENERATOR)}</generator>\n"
        "    <ttl>60</ttl>\n"
        f'    <atom:link href={_attr(self_url)} rel="self" type="application/rss+xml"/>\n'
    )
    items = "\n".join(render_item(p) for p in papers)
    return head + items + "\n  </channel>\n</rss>\n"


def feed_url(base_url: str, feed_id: str) -> str:
    base = (base_url or "").rstrip("/")
    return f"{base}/feeds/{feed_id}.xml" if base else f"feeds/{feed_id}.xml"


def channel_title_for(venue) -> str:
    label = venue.name or venue.id
    if venue.acronym and venue.acronym.lower() not in label.lower():
        label = f"{label} ({venue.acronym})"
    return f"{label} — Research Papers"


def channel_desc_for(venue) -> str:
    kind = {"conference": "conference", "workshop": "workshop", "group": "research group"}.get(venue.kind, "venue")
    return (f"Individual research papers from {venue.name}"
            f" (a security/systems/software research {kind}), aggregated by the"
            " Security Research Papers aggregator.")
