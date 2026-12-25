from secrss.bibtex import build_bibtex, build_citation, parse_bibtex
from secrss.models import Paper

SAMPLE_BIB = r"""
@inproceedings{mariniTAGSan2027,
        title = {{TAGSan}: {Efficient} {Sanitization}},
        booktitle = {{USENIX} {Security}},
        author = {Marini, Matteo and Gorter, Floris},
        month = aug,
        year = {2027},
        keywords = {proj_x, type_conf, type_tier1},
        url = {Paper=https://download.vusec.net/papers/tagsan.pdf Code=https://github.com/vusec/x},
}

@article{someone2020,
  title = {A {Journal} Paper},
  journal = {PoPETs},
  author = {Someone, Else},
  year = {2020},
  doi = {10.2478/popets-2020-0001},
}
"""


def test_parse_bibtex_entries():
    entries = parse_bibtex(SAMPLE_BIB)
    assert len(entries) == 2
    first = entries[0]
    assert first["type"] == "inproceedings"
    f = first["fields"]
    assert f["booktitle"] == "{USENIX} {Security}"
    assert f["month"] == "aug"
    assert f["year"] == "2027"
    assert "Code=https://github.com/vusec/x" in f["url"]


def _paper(**kw):
    base = dict(id="doi:10.1145/test", title="A Paper & Its Limits",
                authors=["A Author", "B Author"], abstract="An abstract.",
                doi="10.1145/test", venue_id="ccs", venue_name="ACM CCS",
                venue_acronym="ACM CCS", venue_kind="conference", year=2024,
                published="2024-11", date_precision="month", pub_type="Conference paper",
                publisher="ACM")
    base.update(kw)
    return Paper(**base)


def test_build_bibtex_inproceedings():
    bib = build_bibtex(_paper())
    assert bib.startswith("@inproceedings{authoracmccs2024,")
    assert "author = {A Author and B Author}" in bib
    assert "doi = {10.1145/test}" in bib
    assert "month = {11}" in bib


def test_build_citation_text():
    cit = build_citation(_paper())
    assert "A Author, and B Author." in cit
    assert "ACM CCS" in cit
    assert "DOI: 10.1145/test." in cit
    assert "2024" in cit
