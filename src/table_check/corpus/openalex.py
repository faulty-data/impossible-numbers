"""OpenAlex query URLs and a strict reading of each work into a candidate."""
from __future__ import annotations

import datetime
import re
import urllib.parse
from dataclasses import dataclass, fields

from table_check.corpus.rules import CC_LICENCES

API_WORKS = "https://api.openalex.org/works"
PER_PAGE = 100
MAX_RESULTS = 10_000
POOL2_PER_PAGE = 200
SELECT = ("id", "doi", "display_name", "publication_date", "type", "language", "is_retracted", "is_paratext",
          "primary_location", "best_oa_location", "abstract_inverted_index")
MAX_POSITION = 9_999
LICENCE_SOURCE = "openalex:best_oa_location.license"

_ID = re.compile(r"https://openalex\.org/(W[1-9][0-9]*)")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_VERSIONS = ("publishedVersion", "acceptedVersion", "submittedVersion")
_DOI_PREFIX = "https://doi.org/"


def works_url(journal_id: str, rules, page: int) -> str:
    """The exact query for one page of one journal's works. Every Creative Commons code is asked for,
    whatever rules.licences holds; the choice of licences applies at sampling."""
    filters = ",".join((
        f"primary_location.source.id:{journal_id}",
        f"from_publication_date:{rules.from_date}",
        f"type:{rules.work_type}",
        "best_oa_location.license:" + "|".join(CC_LICENCES),
    ))
    query = urllib.parse.urlencode(
        {"filter": filters, "select": ",".join(SELECT), "sort": "publication_date:asc",
         "per_page": PER_PAGE, "page": page}, safe=":,|")
    return API_WORKS + "?" + query


def pool2_works_url(publisher_id: str, subfield_id: str, from_date: str, to_date: str, rules, page: int) -> str:
    """The exact query for one page of one slice of the second pool (amendment 1.2): one publisher, one subfield and
    the works published from ``from_date`` to ``to_date`` (one year). It has the first pool's type and licence filters
    and the same select and sort, and pages by page number like the first pool's (OpenAlex answers a cursor only to
    a request with a key). A slice must hold at most 10,000 works, which is why the pool is cut by year."""
    filters = ",".join((
        f"primary_location.source.host_organization_lineage:{publisher_id}",
        f"primary_topic.subfield.id:{subfield_id}",
        f"from_publication_date:{from_date}",
        f"to_publication_date:{to_date}",
        f"type:{rules.work_type}",
        "best_oa_location.license:" + "|".join(CC_LICENCES),
    ))
    query = urllib.parse.urlencode(
        {"filter": filters, "select": ",".join(SELECT), "sort": "publication_date:asc",
         "per_page": POOL2_PER_PAGE, "page": page}, safe=":,|")
    return API_WORKS + "?" + query


# The third pool (amendment 1.3 draft) has no subfield in its query, so it also asks for each work's primary topic.
POOL3_SELECT = SELECT + ("primary_topic",)


def pool3_works_url(phrase: str, from_date: str, to_date: str, rules, page: int) -> str:
    """The exact query for one page of one slice of the third pool (amendment 1.3 draft): works whose title or
    abstract OpenAlex matches to one phrase (quoted), published from ``from_date`` to ``to_date``, with the first
    pool's type and licence filters. OpenAlex matches word stems, so code checks the exact phrase afterwards."""
    if not isinstance(phrase, str) or not phrase.strip() or any(ch in phrase for ch in '"|,:\\'):
        raise ValueError("a phrase must not be empty or hold a double quote, comma, pipe, colon or backslash")
    filters = ",".join((
        f'title_and_abstract.search:"{phrase}"',
        f"from_publication_date:{from_date}",
        f"to_publication_date:{to_date}",
        f"type:{rules.work_type}",
        "best_oa_location.license:" + "|".join(CC_LICENCES),
    ))
    query = urllib.parse.urlencode(
        {"filter": filters, "select": ",".join(POOL3_SELECT), "sort": "publication_date:asc",
         "per_page": POOL2_PER_PAGE, "page": page}, safe=":,|", quote_via=urllib.parse.quote)
    return API_WORKS + "?" + query


def pool4_works_url(subfield_id: str, author_country: str, from_date: str, to_date: str, rules, page: int) -> str:
    """The exact query for one page of one slice of the fourth pool (amendment 1.3 draft): one subfield, works with an
    author at an institution of ``author_country``, published from ``from_date`` to ``to_date``."""
    filters = ",".join((
        f"primary_topic.subfield.id:{subfield_id}",
        f"institutions.country_code:{author_country.lower()}",
        f"from_publication_date:{from_date}",
        f"to_publication_date:{to_date}",
        f"type:{rules.work_type}",
        "best_oa_location.license:" + "|".join(CC_LICENCES),
    ))
    query = urllib.parse.urlencode(
        {"filter": filters, "select": ",".join(SELECT), "sort": "publication_date:asc",
         "per_page": POOL2_PER_PAGE, "page": page}, safe=":,|")
    return API_WORKS + "?" + query


@dataclass(frozen=True)
class Candidate:
    paper_id: str
    doi: str | None
    title: str | None
    publication_date: str
    journal_id: str
    journal_name: str | None
    licence: str
    licence_source: str
    version: str | None
    pdf_url: str | None
    landing_page_url: str | None
    is_retracted: bool
    is_paratext: bool
    language: str | None
    abstract: str | None = None


@dataclass(frozen=True)
class Pool2Candidate(Candidate):
    """A candidate of the second pool: the first pool's fields and the id of the subfield it was found under."""
    subfield_id: str = ""
    topics: tuple = ()           # names of the protocol's named topics whose phrases occur in the title or abstract


@dataclass(frozen=True)
class Pool3Candidate(Pool2Candidate):
    """A candidate of the third pool. ``subfield_id`` is the work's own primary-topic subfield, or None."""
    pool_phrases: tuple = ()     # the pool's phrases found in the title or abstract, in the protocol's order
    part: str = ""               # "priority" or "comparison"


PARTS = ("priority", "comparison")


class InvalidWork(ValueError):
    pass


def read_abstract(obj) -> tuple[str | None, str]:
    """The abstract rebuilt from OpenAlex's abstract_inverted_index (each word mapped to its positions):
    (text, "present"), (None, "absent") or (None, "unreadable"). Nothing is repaired."""
    index = obj.get("abstract_inverted_index") if isinstance(obj, dict) else None
    if index is None or index == {}:
        return None, "absent"
    if not isinstance(index, dict):
        return None, "unreadable"
    placed: dict[int, str] = {}
    for word, positions in index.items():
        if not isinstance(word, str) or not isinstance(positions, list) or not positions:
            return None, "unreadable"
        for p in positions:
            if isinstance(p, bool) or not isinstance(p, int) or not 0 <= p <= MAX_POSITION or p in placed:
                return None, "unreadable"
            placed[p] = word
    text = " ".join(" ".join(placed[p] for p in sorted(placed)).split())
    return (text, "present") if text else (None, "absent")


def _str_or_none(value) -> bool:
    return value is None or isinstance(value, str)


_SOURCE = re.compile(r"https://openalex\.org/(S[1-9][0-9]*)")


def parse_work(obj, journal_id: str | None, subfield_id: str | None = None) -> Candidate:
    """One work as a candidate. ``journal_id`` is the source the query asked for; None (the second pool) takes the
    work's own source, and ``subfield_id`` then marks the candidate as one of the second pool."""
    if not isinstance(obj, dict):
        raise InvalidWork("the work is not an object")
    raw_id = obj.get("id")
    match = _ID.fullmatch(raw_id) if isinstance(raw_id, str) else None
    if not match:
        raise InvalidWork("the work has no valid id")
    paper_id = match.group(1)

    def bad(reason: str) -> InvalidWork:
        return InvalidWork(f"{paper_id}: {reason}")

    doi = obj.get("doi")
    if doi is not None:
        if not isinstance(doi, str) or not doi.startswith(_DOI_PREFIX):
            raise bad("the doi is not a doi link")
        doi = doi[len(_DOI_PREFIX):].lower()
    title = obj.get("display_name")
    if not _str_or_none(title):
        raise bad("the title is not text")
    language = obj.get("language")
    if not _str_or_none(language):
        raise bad("the language is not text")
    date = obj.get("publication_date")
    if not isinstance(date, str) or not _DATE.fullmatch(date):
        raise bad("the publication date is not written YYYY-MM-DD")
    try:
        datetime.date.fromisoformat(date)
    except ValueError:
        raise bad("the publication date is not a real date") from None
    for key in ("is_retracted", "is_paratext"):
        if not isinstance(obj.get(key), bool):
            raise bad(f"{key} is not true or false")

    primary = obj.get("primary_location")
    source = primary.get("source") if isinstance(primary, dict) else None
    if journal_id is None:
        match = _SOURCE.fullmatch(source.get("id")) if isinstance(source, dict) and isinstance(source.get("id"), str) else None
        if not match:
            raise bad("the work has no journal")
        journal_id = match.group(1)
    elif not isinstance(source, dict) or source.get("id") != "https://openalex.org/" + journal_id:
        raise bad("the journal is not the one asked for")
    journal_name = source.get("display_name")
    if not _str_or_none(journal_name):
        raise bad("the journal name is not text")

    best = obj.get("best_oa_location")
    if not isinstance(best, dict):
        raise bad("there is no open copy")
    licence = best.get("license")
    if not isinstance(licence, str) or licence not in CC_LICENCES:
        raise bad("the licence is not a Creative Commons code")
    version = best.get("version")
    if version is not None and version not in _VERSIONS:
        raise bad("the version is not a known version")
    pdf_url = best.get("pdf_url")
    landing = best.get("landing_page_url")
    if not _str_or_none(pdf_url) or not _str_or_none(landing):
        raise bad("a link of the open copy is not text")

    args = (paper_id, doi, title, date, journal_id, journal_name, licence, LICENCE_SOURCE, version,
            pdf_url, landing, obj["is_retracted"], obj["is_paratext"], language, read_abstract(obj)[0])
    return Candidate(*args) if subfield_id is None else Pool2Candidate(*args, subfield_id)


_STRICT = {"paper_id", "publication_date", "journal_id", "licence", "licence_source", "subfield_id"}
_BOOLS = {"is_retracted", "is_paratext"}


def candidate_to_dict(c: Candidate) -> dict:
    d = {f.name: getattr(c, f.name) for f in fields(c)}
    for name in ("topics", "pool_phrases"):
        if name in d:
            d[name] = list(d[name])
    return d


def candidate_from_dict(d) -> Candidate:
    cls = (Pool3Candidate if isinstance(d, dict) and "pool_phrases" in d
           else Pool2Candidate if isinstance(d, dict) and "subfield_id" in d else Candidate)
    names = [f.name for f in fields(cls)]
    if isinstance(d, dict) and set(d) == set(names) - {"abstract"}:
        d = {**d, "abstract": None}   # a harvest made before abstracts were kept
    if not isinstance(d, dict) or set(d) != set(names):
        raise InvalidWork("the candidate does not hold exactly the expected fields")
    if cls in (Pool2Candidate, Pool3Candidate):
        topics = d["topics"]
        if not isinstance(topics, list) or not all(isinstance(t, str) for t in topics):
            raise InvalidWork("the candidate's topics has the wrong type")
        d = {**d, "topics": tuple(topics)}
    if cls is Pool3Candidate:
        phrases = d["pool_phrases"]
        if not isinstance(phrases, list) or not all(isinstance(t, str) for t in phrases):
            raise InvalidWork("the candidate's pool_phrases has the wrong type")
        if d["part"] not in PARTS:
            raise InvalidWork("the candidate's part is not a known part")
        d = {**d, "pool_phrases": tuple(phrases)}
    for name in names:
        value = d[name]
        if name in ("topics", "pool_phrases", "part"):
            continue
        if name == "subfield_id" and cls is Pool3Candidate:
            if not _str_or_none(value):
                raise InvalidWork("the candidate's subfield_id has the wrong type")
            continue
        if name in _BOOLS:
            ok = isinstance(value, bool)
        elif name in _STRICT:
            ok = isinstance(value, str)
        else:
            ok = _str_or_none(value)
        if not ok:
            raise InvalidWork(f"the candidate's {name} has the wrong type")
    return cls(**{name: d[name] for name in names})
