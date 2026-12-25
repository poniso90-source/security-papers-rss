import xml.etree.ElementTree as ET

from secrss.feeds import date_sort_key, render_feed
from secrss.models import Paper


def _paper(**kw):
    base = dict(id="doi:10.1145/x", title="SoK: Cache & Side-Channel Attacks <revisited>",
                authors=["A Author", "B <Author>"], abstract="We study cache attacks & defenses.",
                doi="10.1145/x", paper_url="https://doi.org/10.1145/x",
                venue_id="ccs", venue_name="ACM Conference on Computer and Communications Security",
                venue_acronym="ACM CCS", venue_kind="conference", year=2024,
                published="2024-11-15", date_precision="day",
                pub_type="Conference paper", publisher="ACM",
                keywords=["cache", "side channel"], source="crossref", sources=["crossref"])
    base.update(kw)
    return Paper(**base)


def test_feed_parses_and_fields():
    xml_text = render_feed("Test Feed", "https://example.org/", "desc",
                           [_paper(), _paper(id="t:2", title="No date paper",
                                             doi="", paper_url="https://x/y",
                                             published="2024", date_precision="year")],
                           "https://example.org/feeds/main.xml", limit=10)
    root = ET.fromstring(xml_text)
    assert root.tag == "rss"
    assert root.attrib["version"] == "2.0"
    channel = root.find("channel")
    assert channel.findtext("title") == "Test Feed"
    items = channel.findall("item")
    assert len(items) == 2
    first = items[0]
    assert first.findtext("title") == "SoK: Cache & Side-Channel Attacks <revisited>"
    assert first.findtext("link") == "https://doi.org/10.1145/x"
    assert first.findtext("guid") == "https://doi.org/10.1145/x"
    assert first.find("guid").get("isPermaLink") == "true"
    assert first.findtext("{http://purl.org/dc/elements/1.1/}date") == "2024-11-15"
    creators = first.findall("{http://purl.org/dc/elements/1.1/}creator")
    assert [c.text for c in creators] == ["A Author", "B <Author>"]
    doi_el = first.find("{http://prismstandard.org/namespaces/basic/2.0/}doi")
    assert doi_el.text == "10.1145/x"
    pubdate = first.findtext("pubDate")
    assert pubdate and "2024" in pubdate
    assert first.findtext("{https://sec-papers-rss.github.io/ns/1.0/}year") == "2024"
    assert first.findtext("{https://sec-papers-rss.github.io/ns/1.0/}source") == "crossref"


def test_feed_escapes_content():
    paper = _paper()
    xml_text = render_feed("F", "https://e.org/", "d", [paper], "https://e.org/f.xml", 10)
    assert "&amp;" in xml_text            # ampersands escaped
    assert "&lt;revisited&gt;" in xml_text
    ET.fromstring(xml_text)               # must be well-formed


def test_feed_cap_and_sort():
    papers = [_paper(id=f"t:{i}", title=f"P{i}", year=2020 + (i % 5),
                     published=str(2020 + (i % 5)), date_precision="year")
              for i in range(20)]
    xml_text = render_feed("F", "https://e.org/", "d", papers, "https://e.org/f.xml", limit=5)
    root = ET.fromstring(xml_text)
    assert len(root.find("channel").findall("item")) == 5


def test_year_only_items_have_no_pubdate():
    paper = _paper(published="2023", date_precision="year")
    xml_text = render_feed("F", "https://e.org/", "d", [paper], "https://e.org/f.xml", 10)
    root = ET.fromstring(xml_text)
    item = root.find("channel").find("item")
    assert item.findtext("pubDate") is None
    assert item.findtext("{http://purl.org/dc/elements/1.1/}date") == "2023"


def test_month_precision_pubdate_is_first_of_month():
    paper = _paper(published="2024-03", date_precision="month")
    xml_text = render_feed("F", "https://e.org/", "d", [paper], "https://e.org/f.xml", 10)
    root = ET.fromstring(xml_text)
    item = root.find("channel").find("item")
    assert "Mar 2024" in item.findtext("pubDate")


def test_date_sort_key():
    a = _paper(published="2024-01", date_precision="month")
    b = _paper(published="2024", date_precision="year")
    c = _paper(published="2025-02-01", date_precision="day")
    assert date_sort_key(c) > date_sort_key(a) > date_sort_key(b)


def test_item_without_any_url_still_renders():
    paper = _paper(doi="", paper_url="", publisher_url="", pdf_url="")
    xml_text = render_feed("F", "https://e.org/", "d", [paper], "https://e.org/f.xml", 10)
    root = ET.fromstring(xml_text)
    item = root.find("channel").find("item")
    assert item.findtext("link").startswith("urn:secrss:")
    assert item.findtext("guid").startswith("urn:secrss:")
