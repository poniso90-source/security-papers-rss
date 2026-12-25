import gzip
import json

from secrss.models import Paper
from secrss.store import VenueStore, load_all, save_all


def _paper(pid, title):
    return Paper(id=pid, title=title, venue_id="ccs", venue_name="CCS",
                 venue_acronym="CCS", venue_kind="conference", year=2024)


def test_store_roundtrip(tmp_path):
    store = VenueStore("ccs")
    store.papers["a"] = _paper("a", "Alpha Paper")
    store.papers["b"] = _paper("b", "Beta & <Special> Papers")
    path = tmp_path / "venues" / "ccs.json.gz"
    store.save(path)
    loaded = VenueStore.load(path)
    assert loaded.venue_id == "ccs"
    assert set(loaded.papers) == {"a", "b"}
    assert loaded.papers["b"].title == "Beta & <Special> Papers"


def test_store_deterministic_bytes(tmp_path):
    s1 = VenueStore("x")
    s1.papers["a"] = _paper("a", "Same Paper")
    p1 = tmp_path / "a.json.gz"
    p2 = tmp_path / "b.json.gz"
    s1.save(p1)
    s1.save(p2)
    assert p1.read_bytes() == p2.read_bytes()


def test_save_all_and_load_all(tmp_path):
    s1 = VenueStore("ccs")
    s1.papers["a"] = _paper("a", "Alpha")
    s2 = VenueStore("ndss")
    s2.papers["b"] = _paper("b", "Beta")
    s2.papers["b"].venue_id = "ndss"
    written = save_all({"ccs": s1, "ndss": s2}, tmp_path, only={"ccs", "ndss"})
    assert len(written) == 2
    stores = load_all(tmp_path)
    assert set(stores) == {"ccs", "ndss"}
    assert "Alpha" in stores["ccs"].papers["a"].title


def test_load_missing_store(tmp_path):
    store = VenueStore.load(tmp_path / "nothing.json.gz")
    assert store.venue_id == "nothing"
    assert store.papers == {}
