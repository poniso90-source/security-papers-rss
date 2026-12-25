from secrss.normalize import (build_date, clean_abstract, clean_text, latex_clean,
                              norm_doi, norm_title, parse_iso_date, parse_month,
                              split_authors, split_bibtex_authors, venue_label_key)


def test_norm_title_stable():
    assert norm_title("SoK: Crash-Proof Systems!") == norm_title("sok  crash proof   systems")
    assert norm_title("Attack of the Clones") != norm_title("Attack of the Cloned")


def test_norm_doi_variants():
    assert norm_doi("https://doi.org/10.1145/123.456") == "10.1145/123.456"
    assert norm_doi("DOI:10.1145/XYZ") == "10.1145/xyz"
    assert norm_doi("10.1007/978-3-030-1") == "10.1007/978-3-030-1"
    assert norm_doi("not-a-doi") == ""
    assert norm_doi("") == ""
    assert norm_doi(None) == ""


def test_clean_text_and_abstract():
    jats = "<jats:title>Abstract</jats:title><jats:p>We study &amp; evaluate 10<sup>3</sup> nodes.</jats:p>"
    assert clean_abstract(jats) == "We study & evaluate 103 nodes."
    assert clean_text("<p>Hello<br>World</p>") == "Hello World"


def test_split_authors_html():
    raw = "Tongxin Wei (Nankai University), Ding Wang (Nankai University) and Yuehuan Wang (VU)"
    assert split_authors(raw) == ["Tongxin Wei", "Ding Wang", "Yuehuan Wang"]
    assert split_authors("Alice, Bob, et al.") == ["Alice", "Bob"]
    assert split_authors("") == []


def test_split_bibtex_authors():
    raw = "Marini, Matteo and Gorter, Floris and Giuffrida, Cristiano"
    assert split_bibtex_authors(raw) == ["Marini, Matteo", "Gorter, Floris", "Giuffrida, Cristiano"]


def test_build_date_precision():
    assert build_date(2024, 8, 14) == ("2024-08-14", "day")
    assert build_date(2024, "aug") == ("2024-08", "month")
    assert build_date(2024) == ("2024", "year")
    assert build_date(None) == ("", "")
    assert build_date("1999", "Sept") == ("1999-09", "month")


def test_parse_month_names():
    assert parse_month("august") == 8
    assert parse_month("Sept") == 9
    assert parse_month(8) == 8
    assert parse_month("weird") is None


def test_parse_iso_date():
    assert parse_iso_date("2024-08-14") == (2024, 8, 14)
    assert parse_iso_date("2024-08") == (2024, 8, None)
    assert parse_iso_date("2024") == (2024, None, None)
    assert parse_iso_date("garbage") == (None, None, None)


def test_latex_clean():
    assert latex_clean("{TAGSan}: {Efficient} {Sanitization}") == "TAGSan: Efficient Sanitization"
    assert latex_clean("S\\&{P}") == "S&P"
    assert latex_clean("kernel\\_data attacks") == "kernel_data attacks"


def test_venue_label_key():
    assert venue_label_key("EuroSec 2025") == venue_label_key("EuroSec")
    assert venue_label_key("{USENIX} {Security}") == "usenix security"
    assert venue_label_key("S&P") == "s p"
