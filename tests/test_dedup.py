from secrss.dedup import global_dedup, match_keys, merge_into, reconcile
from secrss.models import Paper


def _p(pid, title, doi="", venue="ccs", year=2024, source="crossref", **kw):
    fields = dict(id=pid, title=title, doi=doi, venue_id=venue,
                  venue_name=venue, venue_acronym="V", venue_kind="conference",
                  year=year, source=source, sources=[source])
    fields.update(kw)
    return Paper(**fields)


def test_match_keys_doi_and_title():
    p = _p("x", "A Study of Cache Attacks", doi="10.1145/1")
    keys = match_keys(p)
    assert any(k.startswith("doi:10.1145/1") for k in keys)
    assert any(k.startswith("ty:a study of cache attacks|2024") for k in keys)


def test_reconcile_merges_by_doi_and_fills_missing():
    store = {}
    existing = _p("doi:10.1145/1", "Paper Alpha", doi="10.1145/1", abstract="full abstract")
    reconcile(store, [existing])
    incoming = _p("t:other", "Paper Alpha", doi="10.1145/1", pdf_url="https://x/p.pdf", source="usenix")
    stats = reconcile(store, [incoming])
    assert len(store) == 1
    paper = next(iter(store.values()))
    assert paper.abstract == "full abstract"          # kept, equal-rank protection
    assert paper.pdf_url == "https://x/p.pdf"         # filled from new record
    assert "usenix" in paper.sources
    assert stats["added"] == 0
    assert stats["merged"] == 1


def test_reconcile_merges_by_title_when_no_doi():
    store = {}
    reconcile(store, [_p("a", "The Title of Doom", year=2023, authors=["A"])])
    reconcile(store, [_p("b", "the title  of doom!", year=2023, source="dblp", paper_url="https://u")])
    assert len(store) == 1
    paper = next(iter(store.values()))
    assert paper.paper_url == "https://u"
    assert paper.authors == ["A"]


def test_merge_rank_policy():
    old = _p("a", "T", source="dblp", abstract="")
    new = _p("b", "T", source="crossref", abstract="crossref abstract", publisher="ACM")
    merge_into(old, new)
    assert old.abstract == "crossref abstract"
    assert old.publisher == "ACM"
    # better-ranked source must not overwrite non-empty lower-ranked field
    old2 = _p("c", "T2", source="usenix", abstract="scraper abstract")
    new2 = _p("d", "T2", source="dblp", abstract="dblp abstract")
    merge_into(old2, new2)
    assert old2.abstract == "scraper abstract"


def test_date_precision_upgrade():
    old = _p("a", "T", published="2024", date_precision="year")
    new = _p("b", "T", published="2024-08-14", date_precision="day")
    merge_into(old, new)
    assert old.published == "2024-08-14" and old.date_precision == "day"


def test_global_dedup_group_venue_yields_to_conference():
    stores = {
        "ccs": {"1": _p("1", "VU Paper About Spectre", venue="ccs", venue_name="CCS", doi="10.1145/9")},
        "vusec": {"2": _p("2", "VU Paper About Spectre", venue="vusec", venue_name="VUSec",
                          venue_kind="group", pdf_url="https://vusec.net/x.pdf",
                          source="vusec")},
    }
    result = global_dedup(stores, ["ccs", "vusec"])
    assert len(stores["ccs"]) == 1
    assert len(stores["vusec"]) == 0
    paper = stores["ccs"]["1"]
    assert paper.pdf_url == "https://vusec.net/x.pdf"   # fields merged in
    assert "vusec" in paper.sources
    assert result["stats"]["moved"] >= 1


def test_fuzzy_dedup_same_venue_year():
    stores = {
        "ndss": {
            "1": _p("1", "A Comprehensive Memory Safety Analysis of Bootloaders", venue="ndss", year=2025),
            "2": _p("2", "A Comprehensive Memory Safety Analysis of Bootloaders!", venue="ndss", year=2025),
        }
    }
    global_dedup(stores, ["ndss"])
    assert len(stores["ndss"]) == 1
