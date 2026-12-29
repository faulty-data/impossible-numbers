# tests/corpus/fixtures.py
"""Helpers for the corpus tests: a protocol and a journal list in a folder; OpenAlex works and pages."""
import hashlib
from pathlib import Path
from table_check.corpus.rules import CC_LICENCES
JOURNALS = (("Journal One", "S10", "1111-1111"), ("Journal Two", "S11", "1234-5678"))
def journals_text(journals=JOURNALS, approved=False):
    status, on = ("APPROVED", "2026-12-14") if approved else ("DRAFT", "")
    head = (f'[list]\nversion = "1"\nstatus = "{status}"\napproved_on = "{on}"\nchecked_on = "2026-12-14"\n'
            'source = "https://api.openalex.org/sources"\n')
    return head + "".join(f'\n[[journal]]\nname = "{n}"\nopenalex_id = "{i}"\nissn_l = "{s}"\n' for n, i, s in journals)
def write_protocol(folder, journals=JOURNALS, approved=False, licences=CC_LICENCES,
                   versions=("publishedVersion",), sample_size=3, seed="s1"):
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    jt = journals_text(journals, approved)
    (folder / "journals.toml").write_text(jt, encoding="utf-8", newline="\n")
    sha = hashlib.sha256(jt.encode("utf-8")).hexdigest()
    q = lambda xs: "[" + ", ".join(f'"{x}"' for x in xs) + "]"
    text = ('[protocol]\nversion = "1"\nstatus = "final"\n[params]\n\n[corpus]\n'
            f'journals = "journals.toml"\njournals_sha256 = "{sha}"\nfrom_date = "2000-01-01"\n'
            f'work_type = "article"\nlicences = {q(licences)}\nversions = {q(versions)}\n'
            f'sample_size = {sample_size}\nseed = "{seed}"\n')
    p = folder / "protocol.toml"
    p.write_text(text, encoding="utf-8", newline="\n")
    return p
import json, math
from table_check.corpus.fetch import FetchResult
from table_check.corpus.journals import load_journals
from table_check.corpus.openalex import PER_PAGE, works_url
from table_check.corpus.rules import load_corpus_rules
def work(n, journal_id="S10", journal_name="Journal One", licence="cc-by", version="publishedVersion",
         pdf=True, date="2012-12-01", retracted=False, paratext=False):
    """An OpenAlex work in the shape the API returns (fact 12), with made-up ids and URLs."""
    loc = {"is_oa": True, "landing_page_url": f"https://doi.org/10.9999/w{n}",
           "pdf_url": f"https://example.org/pdf/W{n}.pdf" if pdf else None,
           "source": {"id": f"https://openalex.org/{journal_id}", "display_name": journal_name},
           "license": licence, "license_id": f"https://openalex.org/licenses/{licence}", "version": version,
           "is_accepted": version in ("publishedVersion", "acceptedVersion"),
           "is_published": version == "publishedVersion"}
    return {"id": f"https://openalex.org/W{n}", "doi": f"https://doi.org/10.9999/W{n}", "display_name": f"Paper {n}",
            "publication_date": date, "type": "article", "language": "en", "is_retracted": retracted,
            "is_paratext": paratext, "primary_location": loc, "best_oa_location": dict(loc)}
def page(count, works):
    body = json.dumps({"meta": {"count": count, "per_page": PER_PAGE}, "results": works}).encode("utf-8")
    return FetchResult(200, "application/json", body, "api.openalex.org")
def scripted_harvest(protocol, by_journal):
    """The answers a harvest needs: every listed journal's works, PER_PAGE to a page; no works is one empty page."""
    rules = load_corpus_rules(protocol)
    out = {}
    for j in load_journals(rules.journals_path).journals:
        works = by_journal.get(j.openalex_id, [])
        for p in range(1, max(1, math.ceil(len(works) / PER_PAGE)) + 1):
            out[works_url(j.openalex_id, rules, p)] = page(len(works), works[(p - 1) * PER_PAGE: p * PER_PAGE])
    return out
