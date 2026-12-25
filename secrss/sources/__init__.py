"""Source registry: discovery sources and scraper engines."""

from __future__ import annotations

from . import crossref, dblp, generic, ieee, ndss, usenix, vusec  # noqa: F401
from . import openalex  # noqa: F401  (enrichment-only source)

SCRAPER_ENGINES = {
    "usenix": usenix.fetch_venue,
    "ndss": ndss.fetch_venue,
    "vusec": vusec.fetch_venue,
    "generic": generic.fetch_venue,
    "ieee": ieee.fetch_venue,
}

DISCOVERY_SOURCES = {
    "crossref": crossref.fetch_venue,
    "dblp": dblp.fetch_venue,
    **SCRAPER_ENGINES,
}

# Default discovery priority. DBLP intentionally last: it is only a fallback
# when better sources (official scrapers, publisher-registered Crossref
# metadata) cannot provide the paper information.
SOURCE_PRIORITY = ["scraper", "crossref", "dblp"]


def venue_source_chain(venue):
    """Ordered list of source names available for a venue."""
    chain = []
    if venue.scraper:
        engine = venue.scraper.get("engine", "generic")
        if engine in SCRAPER_ENGINES:
            chain.append("scraper")
    if venue.crossref:
        chain.append("crossref")
    if venue.dblp_stream:
        chain.append("dblp")
    return chain


def fetch_source(name: str, venue, ctx):
    """Dispatch a discovery source; returns a generator of papers."""
    if name == "scraper":
        engine = venue.scraper.get("engine", "generic")
        fn = SCRAPER_ENGINES[engine]
        return fn(venue, ctx)
    if name in ("crossref", "dblp"):
        return DISCOVERY_SOURCES[name](venue, ctx)
    raise KeyError(f"unknown source: {name}")
