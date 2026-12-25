"""Text normalization helpers: titles, authors, dates, abstracts, LaTeX."""

from __future__ import annotations

import html as _html
import re
import unicodedata

_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_TAGS_RE = re.compile(
    r"</?(?:jats:p|jats:title|jats:sec|jats:table|p|br|h[1-6]|div|li|tr)\b[^>]*/?>", re.I)
_JATS_RE = re.compile(r"</?jats:[a-zA-Z]+[^>]*>")
_WS_RE = re.compile(r"\s+")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([.,;:!?)\]])")
_NONALNUM_RE = re.compile(r"[^a-z0-9]+")
_DOI_PREFIXES = ("https://doi.org/", "http://doi.org/", "dx.doi.org/", "doi.org/", "doi:", "info:doi/")

_DATE_PRECISION_RANK = {"": 0, "year": 1, "month": 2, "day": 3}

_MONTH_NAMES = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_MONTH_NUM_TO_NAME = {1: "jan", 2: "feb", 3: "mar", 4: "apr", 5: "may", 6: "jun",
                      7: "jul", 8: "aug", 9: "sep", 10: "oct", 11: "nov", 12: "dec"}


def date_precision_rank(precision: str) -> int:
    return _DATE_PRECISION_RANK.get((precision or "").lower(), 0)


def clean_text(text: str | None) -> str:
    """Strip HTML/JATS tags, unescape entities, collapse whitespace."""
    if not text:
        return ""
    text = str(text)
    # block-level tags become separators; remaining (inline) tags vanish so
    # that "10<sup>3</sup>" stays "103"
    text = _BLOCK_TAGS_RE.sub(" ", text)
    text = _TAG_RE.sub("", text)
    text = _html.unescape(text)
    text = _WS_RE.sub(" ", text).strip()
    # join whitespace artifacts before punctuation ("significantly .")
    return _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)


def clean_abstract(text: str | None) -> str:
    """Clean an abstract; remove a leading 'Abstract' heading if present."""
    text = clean_text(text)
    text = re.sub(r"^abstract[:.\s–—-]*", "", text, flags=re.IGNORECASE)
    return text.strip()


def norm_title(title: str | None) -> str:
    """Aggressive normalization used for dedup keying."""
    t = unicodedata.normalize("NFKD", title or "").casefold()
    t = t.replace("’", "").replace("‘", "").replace("“", "").replace("”", "")
    t = _NONALNUM_RE.sub(" ", t)
    return _WS_RE.sub(" ", t).strip()


def norm_doi(doi: str | None) -> str:
    """Normalize a DOI: strip resolver prefixes, lowercase."""
    if not doi:
        return ""
    d = str(doi).strip().lower().rstrip(".")
    for prefix in _DOI_PREFIXES:
        if d.startswith(prefix):
            d = d[len(prefix):]
            break
    d = d.strip()
    if d.startswith("10."):
        return d
    return ""


def doi_url(doi: str | None) -> str:
    d = norm_doi(doi)
    return f"https://doi.org/{d}" if d else ""


def strip_affiliations(author_str: str) -> str:
    """Remove parenthesized/bracketed affiliation fragments from an author string."""
    s = re.sub(r"\([^)]*\)", " ", author_str)
    s = re.sub(r"\[[^\]]*\]", " ", s)
    return _WS_RE.sub(" ", s).strip()


def split_authors(raw: str | None) -> list[str]:
    """Split an HTML-ish author string ('A (X), B and C') into clean names."""
    if not raw:
        return []
    raw = strip_affiliations(str(raw))
    raw = re.sub(r"\s+and\s+", " and ", raw)
    parts = [p.strip(" ;,") for p in re.split(r"[;,]|\sand\s|\s&\s", raw)]
    out: list[str] = []
    for p in parts:
        p = re.sub(r"^(?:and|&)\s+", "", p).strip()
        if not p:
            continue
        if p.lower() in {"et al.", "et al", "others"}:
            continue
        out.append(p)
    return out


def split_bibtex_authors(raw: str | None) -> list[str]:
    """Split a BibTeX author list on ' and ' (BibTeX semantics)."""
    if not raw:
        return []
    names = []
    for name in re.split(r"\s+and\s+", str(raw)):
        name = name.strip("{} \n\t")
        if name:
            names.append(name)
    return names


def parse_month(value) -> int | None:
    """Month from a name or number; None when unknown."""
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1 <= value <= 12 else None
    s = str(value).strip().lower()
    if not s:
        return None
    if s.isdigit():
        n = int(s)
        return n if 1 <= n <= 12 else None
    return _MONTH_NAMES.get(s[:9])


def month_num_to_name(m: int) -> str:
    return _MONTH_NUM_TO_NAME.get(m, "")


def build_date(year=None, month=None, day=None):
    """Return (iso_date_or_year_string, precision) without fabricating parts."""
    try:
        y = int(year) if year is not None else None
    except (TypeError, ValueError):
        y = None
    if not y:
        return "", ""
    m = parse_month(month)
    if not m:
        return str(y), "year"
    try:
        d = int(day) if day is not None else None
    except (TypeError, ValueError):
        d = None
    if d and 1 <= d <= 31:
        return f"{y:04d}-{m:02d}-{d:02d}", "day"
    return f"{y:04d}-{m:02d}", "month"


def parse_iso_date(value: str | None):
    """Parse 'YYYY[-MM[-DD]]' -> (year, month, day) with None for unknown parts."""
    if not value:
        return None, None, None
    m = re.match(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", str(value).strip())
    if not m:
        return None, None, None
    y = int(m.group(1))
    mo = int(m.group(2)) if m.group(2) else None
    d = int(m.group(3)) if m.group(3) else None
    return y, mo, d


def latex_clean(value: str | None) -> str:
    """Minimal LaTeX field cleanup: escapes and grouping braces."""
    if not value:
        return ""
    s = str(value)
    s = re.sub(r"\\([&%_#{}$~^])", r"\1", s)
    s = _html.unescape(s)
    s = s.replace("\\", "")
    s = s.replace("{", "").replace("}", "")
    return _WS_RE.sub(" ", s).strip()


def strip_trailing_year(value: str) -> str:
    """'EuroSec 2025' -> 'EuroSec' (used when matching venue labels)."""
    return re.sub(r"\s*\d{2,4}\s*$", "", value).strip()


def venue_label_key(value: str | None) -> str:
    """Normalized key for matching venue/booktitle labels."""
    if not value:
        return ""
    s = latex_clean(value)
    s = strip_trailing_year(s)
    s = s.casefold()
    s = re.sub(r"^proceedings of (the )?", "", s)
    s = _NONALNUM_RE.sub(" ", s)
    return _WS_RE.sub(" ", s).strip()


def truncate(text: str | None, limit: int = 300) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"
