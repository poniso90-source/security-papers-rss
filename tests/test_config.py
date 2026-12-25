from secrss.config import ConfigError, compute_scraper_years, load_settings, load_venues
from secrss.sources import SOURCE_PRIORITY, venue_source_chain


def test_settings_loads():
    settings = load_settings(__import__("pathlib").Path(__file__).resolve().parent.parent)
    assert settings.get("feeds.main_max_items", 0) == 300
    assert "default" in (settings.get("profiles") or {})
    assert settings.get("profiles.bootstrap.dblp_mode") == "sweep"


def test_venues_load_and_are_unique():
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    venues = load_venues(root)
    ids = [v.id for v in venues]
    assert len(ids) == len(set(ids))
    by_id = {v.id: v for v in venues}
    # all required conferences from the project spec are present
    required = ["sp", "usenix-security", "ccs", "ndss", "asiaccs", "esorics", "codaspy",
                "acsac", "raid", "pets", "eurosp", "dimva", "soups", "sacmat", "wisec",
                "securecomm", "trustcom", "icics", "isc", "ifip-sec", "sosp", "osdi",
                "usenix-atc", "eurosys", "asplos", "isca", "micro", "pldi", "popl",
                "oopsla", "icse", "fse", "ase", "issta", "saner", "msr", "woot",
                "eurosec", "hotos", "vusec"]
    for vid in required:
        assert vid in by_id, f"missing venue {vid}"
    # workshops are separate venues
    assert by_id["woot"].kind == "workshop"
    assert by_id["eurosec"].kind == "workshop"
    assert by_id["ndss-bar"].kind == "workshop"
    assert by_id["ndss-madweb"].kind == "workshop"
    assert by_id["vusec"].kind == "group"
    # group venue comes last so cross-venue dedup keeps recognized venues
    assert ids[-1] == "vusec"


def test_booktitle_map_targets_exist():
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    venues = load_venues(root)
    ids = {v.id for v in venues}
    for v in venues:
        for label, target in (v.booktitle_map or {}).items():
            assert target in ids, f"vusec map target '{target}' not a venue id"


def test_source_chains():
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    venues = {v.id: v for v in load_venues(root)}
    chain = venue_source_chain(venues["usenix-security"])
    assert chain == ["scraper", "dblp"]
    assert venue_source_chain(venues["ccs"]) == ["crossref", "dblp"]
    assert venue_source_chain(venues["ndss"]) == ["scraper", "dblp"]
    assert venue_source_chain(venues["vusec"]) == ["scraper"]
    assert "dblp" in SOURCE_PRIORITY and SOURCE_PRIORITY[-1] == "dblp"


def test_scraper_years_variants():
    assert compute_scraper_years([2024, 2025], 2026) == [2024, 2025]
    assert compute_scraper_years(3, 2026) == [2024, 2025, 2026]
    assert compute_scraper_years("current", 2026) == "current"
    assert compute_scraper_years(None, 2026) == "current"


def test_pub_type_by_kind():
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    venues = {v.id: v for v in load_venues(root)}
    assert venues["ccs"].pub_type == "Conference paper"
    assert venues["woot"].pub_type == "Workshop paper"
    assert venues["vusec"].pub_type == "Research paper"
