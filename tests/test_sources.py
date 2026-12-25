import json

from secrss.models import Paper
from secrss.sources.crossref import _match_record, _record_to_paper
from secrss.sources.openalex import _reconstruct_abstract
from secrss.sources.usenix import _choose_pdf, _parse_paper_page
from secrss.sources.vusec import _clean_keywords, _extract_urls

# ---------------------------------------------------------------- Crossref


def _venue_from_config(vid="ccs"):
    from pathlib import Path
    venues = {v.id: v for v in __import__("secrss.config", fromlist=["load_venues"]).load_venues(
        Path(__file__).resolve().parent.parent)}
    return venues[vid]


def test_crossref_match_and_exclude():
    q = {"container": ["IEEE Symposium on Security and Privacy"], "prefixes": ["10.1109"],
         "exclude": ["European"]}
    rec = {"container-title": ["2024 IEEE Symposium on Security and Privacy (SP)"],
           "DOI": "10.1109/SP54263.2024.00001"}
    assert _match_record(q, rec)
    assert not _match_record(q, {**rec, "container-title": ["2024 IEEE European Symposium on Security and Privacy (EuroS&P)"]})
    assert not _match_record(q, {**rec, "DOI": "10.1145/0000"})


def test_crossref_issue_filter_pacmpl():
    q = {"container": ["Proceedings of the ACM on Programming Languages"],
         "issues": ["POPL"], "prefixes": ["10.1145"], "type": "journal-article"}
    ok = {"container-title": ["Proceedings of the ACM on Programming Languages"],
          "issue": "POPL", "DOI": "10.1145/1"}
    oopsla = {**ok, "issue": "OOPSLA2"}
    assert _match_record(q, ok)
    assert not _match_record(q, oopsla)


def test_crossref_record_to_paper():
    venue = _venue_from_config("ccs")
    rec = {
        "DOI": "10.1145/3658644.3690208",
        "title": ["A Title with & Symbols"],
        "author": [{"given": "A", "family": "Author"}, {"name": "Solo Person"}],
        "abstract": "<jats:p>An abstract &amp; more.</jats:p>",
        "issued": {"date-parts": [[2024, 11, 15]]},
        "container-title": ["Proceedings of the 2024 ACM SIGSAC Conference on Computer and Communications Security"],
        "publisher": "Association for Computing Machinery",
        "type": "proceedings-article",
        "subject": ["Security and privacy"],
    }
    paper = _record_to_paper(venue, {"container": ["Conference on Computer and Communications Security"],
                                     "prefixes": ["10.1145"], "type": "proceedings-article"}, rec)
    assert paper.title == "A Title with & Symbols"
    assert paper.authors == ["A Author", "Solo Person"]
    assert paper.abstract == "An abstract & more."
    assert paper.doi == "10.1145/3658644.3690208"
    assert paper.paper_url == "https://doi.org/10.1145/3658644.3690208"
    assert paper.published == "2024-11-15" and paper.date_precision == "day"
    assert paper.pub_type == "Conference paper"
    assert paper.keywords == ["Security and privacy"]


# ---------------------------------------------------------------- USENIX

USENIX_HTML = """
<html><head>
<meta name="citation_title" content="Analyzing the {AI} Ecosystem">
<meta name="citation_author" content="Cassidy Gibson">
<meta name="citation_author" content="Daniel Olszewski">
</head><body>
<article id="node-1" class="node node-paper view-mode-full"><div class="content">
<div class="field field-name-field-paper-people-text"><div class="field-label">Authors:&nbsp;</div></div>
<div class="field field-name-field-paper-description"><div class="field-label">Abstract:&nbsp;</div>
<div class="field-items"><div class="field-item"><p>We evaluate 10 systems, &amp; find issues.
Costs rise <em>significantly</em>.</p></div></div></div>
<a href="https://www.usenix.org/system/files/conference/usenixsecurity25/sec25cycle1-prepub-700-gibson.pdf">pre</a>
<a href="https://www.usenix.org/system/files/usenixsecurity25-gibson.pdf">final</a>
</div></article></body></html>
"""


class _Resp:
    def __init__(self, text, status=200):
        self.text = text
        self.status = status
        self.ok = status == 200


def test_usenix_paper_page_parse():
    paper = _parse_paper_page(_Resp(USENIX_HTML), _venue_from_config("usenix-security"),
                              2025, "https://www.usenix.org/conference/usenixsecurity25/presentation/gibson",
                              "2025-08-11")
    assert paper is not None
    assert paper.title == "Analyzing the AI Ecosystem"  # acronym braces stripped
    assert paper.authors == ["Cassidy Gibson", "Daniel Olszewski"]
    assert paper.abstract.startswith("We evaluate 10 systems")
    assert paper.abstract.endswith("significantly.")
    assert paper.pdf_url == "https://www.usenix.org/system/files/usenixsecurity25-gibson.pdf"
    assert paper.published == "2025-08-11" and paper.date_precision == "day"
    assert paper.publisher == "USENIX Association"
    assert paper.year == 2025


def test_usenix_panel_page_skipped():
    html = USENIX_HTML.replace("node node-paper", "node node-panel")
    assert _parse_paper_page(_Resp(html), _venue_from_config("usenix-security"), 2025, "u", "") is None


def test_usenix_pdf_choice_prefers_final():
    links = [
        "https://www.usenix.org/system/files/conference/usenixsecurity25/sec25cycle1-prepub-700-gibson.pdf",
        "https://www.usenix.org/system/files/usenixsecurity25-gibson.pdf",
    ]
    assert _choose_pdf(links) == links[1]


# ---------------------------------------------------------------- VUSec helpers

def test_vusec_url_extraction():
    paper_url, code_url = _extract_urls("Paper=https://download.vusec.net/papers/x.pdf Code=https://github.com/vusec/x")
    assert paper_url == "https://download.vusec.net/papers/x.pdf"
    assert code_url == "https://github.com/vusec/x"
    paper_url2, _ = _extract_urls("https://example.org/paper.html")
    assert paper_url2 == "https://example.org/paper.html"


def test_vusec_keyword_tags():
    kws, pub_type = _clean_keywords("class_sanitizer, proj_theseus, type_conf, type_top")
    assert pub_type == "Conference paper"
    assert kws == []


# ---------------------------------------------------------------- OpenAlex

def test_openalex_abstract_reconstruction():
    inv = {"We": [0], "study": [1], "cache": [2], "attacks": [3]}
    assert _reconstruct_abstract(inv) == "We study cache attacks"
    assert _reconstruct_abstract(None) == ""


# ---------------------------------------------------------------- NDSS

NDSS_HTML = """
<html><body>
<h1>&#8221;Who is Trying to Access My Account?&#8221; Exploring User Perceptions</h1>
<section class="new-wrapper paper-single">
<article class="post-1 ndss-paper type-ndss-paper status-publish hentry category-ndss-2025 tag-fall-cycle-2025">
  <div class="entry-content">
  <div class="paper-data">
    <p><strong>
    <p>Tongxin Wei (Nankai University), Ding Wang (Nankai University)</p>
    </strong></p>
    <p><p>Risk-based authentication (RBA) is gaining popularity. Long enough abstract text here
    to satisfy the fallback length requirement and describe the study thoroughly.</p></p>
  </div>
  <a href="https://www.ndss-symposium.org/wp-content/uploads/2025-133-paper.pdf">PDF</a>
  </div>
</article>
</section></body></html>
"""


def test_ndss_paper_page_parse():
    from secrss.sources.ndss import _parse_paper_page
    venue = _venue_from_config("ndss")
    paper = _parse_paper_page(_Resp(NDSS_HTML), venue, 2025,
                              "https://www.ndss-symposium.org/ndss-paper/who-is-trying/")
    assert paper is not None
    assert paper.title == "”Who is Trying to Access My Account?” Exploring User Perceptions"
    assert paper.authors == ["Tongxin Wei", "Ding Wang"]
    assert paper.abstract.startswith("Risk-based authentication (RBA) is gaining popularity.")
    assert paper.pdf_url == "https://www.ndss-symposium.org/wp-content/uploads/2025-133-paper.pdf"
    assert paper.year == 2025
    assert paper.publisher == "NDSS Symposium"
    assert paper.published == "2025" and paper.date_precision == "year"
