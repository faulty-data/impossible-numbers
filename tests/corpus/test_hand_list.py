# tests/corpus/test_hand_list.py: the page of papers to download by hand, and the import of the saved PDFs
import csv, datetime as dt, hashlib, io, json
import pytest
from table_check.__main__ import main
from table_check.corpus import handlist
from table_check.corpus.fetch import FakeFetcher
from table_check.corpus.handlist import hand_list_html, make_hand_list
from table_check.corpus.harvest import harvest
from table_check.corpus.sample import read_candidates, sample_plan
from table_check.corpus.hand import host_of
from tests.corpus.fixtures import scripted_harvest, work, write_protocol
from tests.corpus.test_calibration_list import LIST as CAL_LIST
NOW = lambda: dt.datetime(2026, 12, 14, 8, 0, tzinfo=dt.timezone.utc)


def listing(tmp_path, pattern, hand_papers=2, size=4, titles=None, calibration=False):
    """A harvest (no sample, no frozen protocol) whose k-th paper sits on host '<pattern[k]>.org' ('h.org' is the hand host)."""
    proto = write_protocol(tmp_path / "p", approved=True, sample_size=size)
    extra = ""
    if calibration:
        (tmp_path / "p" / "calibration.toml").write_text(CAL_LIST, encoding="utf-8", newline="\n")
        sha = hashlib.sha256(CAL_LIST.encode("utf-8")).hexdigest()
        extra += f'\n[calibration]\npapers = "calibration.toml"\npapers_sha256 = "{sha}"\n'
    if hand_papers is not None:
        extra += f'\n[hand]\nhosts = ["h.org"]\npapers = {hand_papers}\n'
    with open(proto, "a", encoding="utf-8", newline="\n") as f:
        f.write(extra)
    works = []
    for i, ch in enumerate(pattern, start=1):
        w = work(i)
        w["primary_location"]["pdf_url"] = w["best_oa_location"]["pdf_url"] = f"https://{ch}.org/pdf/W{i}.pdf"
        if titles and i in titles:
            w["display_name"] = titles[i]
        works.append(w)
    out = tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": works})), now=NOW)
    return proto, out


def read(out, name): return (out / name).read_text(encoding="utf-8")


def expected_slots(proto, out, hand_papers, calibration=False):
    from table_check.corpus.rules import load_corpus_rules
    cands, _ = read_candidates(out)
    exclude = frozenset({"W2", "W5"}) if calibration else frozenset()
    order = sample_plan(cands, load_corpus_rules(proto), exclude, None)[0]
    by_id = {c.paper_id: c for c in cands}
    return [p for p in order if host_of(by_id[p].pdf_url) == "h.org"][:hand_papers]


def test_the_slots_are_the_first_hand_host_papers_of_the_sample_order(tmp_path):
    proto, out = listing(tmp_path, "hhhhhhheee" * 2 + "eeee", hand_papers=3, size=6)
    s = make_hand_list(out, proto, now=NOW)
    want = expected_slots(proto, out, 3)
    data = json.loads(read(out, "hand-list.json"))
    assert [x["paper_id"] for x in data["slots"]] == want and len(want) == 3
    assert [x["n"] for x in data["slots"]] == [1, 2, 3]
    assert s.slots == 3 and s.by_host == {"h.org": 3}
    x = data["slots"][0]
    assert set(x) == {"n", "paper_id", "doi", "journal_name", "year", "title", "pdf_url", "doi_url"}
    assert x["doi"] == f"10.9999/{x['paper_id'].lower()}" and x["doi_url"] == f"https://doi.org/{x['doi']}"
    assert x["year"] == "2012" and x["journal_name"] == "Journal One"
    assert set(data) == {"protocol_sha256", "candidates_sha256", "calibration_sha256", "us_terms_sha256", "hosts",
                         "papers", "slots", "created_utc"}
    assert data["hosts"] == ["h.org"] and data["papers"] == 3 and data["created_utc"] == "2026-12-14T08:00:00Z"


def test_the_list_names_the_checksums_of_its_inputs(tmp_path):
    proto, out = listing(tmp_path, "hhhhhh", hand_papers=2, size=4)
    make_hand_list(out, proto, now=NOW)
    data = json.loads(read(out, "hand-list.json"))
    assert data["protocol_sha256"] == hashlib.sha256(proto.read_bytes()).hexdigest()
    assert data["candidates_sha256"] == json.loads(read(out, "harvest.json"))["candidates_sha256"]
    assert data["calibration_sha256"] is None and data["us_terms_sha256"] is None


def test_calibration_papers_are_left_out_and_their_checksum_is_named(tmp_path):
    proto, out = listing(tmp_path, "hhhhhhhhhh", hand_papers=4, size=6, calibration=True)
    make_hand_list(out, proto, now=NOW)
    data = json.loads(read(out, "hand-list.json"))
    ids = [x["paper_id"] for x in data["slots"]]
    assert ids == expected_slots(proto, out, 4, calibration=True) and not {"W2", "W5"} & set(ids)
    assert data["calibration_sha256"] == hashlib.sha256(CAL_LIST.encode("utf-8")).hexdigest()


def test_a_list_can_be_made_again_and_replaces_the_files(tmp_path):
    proto, out = listing(tmp_path, "hhhhhh", hand_papers=2, size=4)
    make_hand_list(out, proto, now=NOW)
    first = {n: read(out, n) for n in ("hand-list.json", "hand-list.html", "hand-list.csv")}
    make_hand_list(out, proto, now=NOW)
    assert {n: read(out, n) for n in first} == first
    assert not list(out.glob(".tmp-*"))


def test_without_a_hand_table_the_list_is_refused(tmp_path, capsys):
    proto, out = listing(tmp_path, "hhhhhh", hand_papers=None)
    assert main(["corpus-hand-list", str(out), "--protocol", str(proto)]) == 2
    assert "hand" in capsys.readouterr().err and not (out / "hand-list.json").exists()


def test_the_csv_has_the_columns_and_defuses_formulas(tmp_path):
    titles = {1: "=HYPERLINK(1)", 2: "+1 title", 3: "-2 title", 4: "@sum", 5: 'A, "quoted" title',
              6: "\t=tab first", 7: "\rreturn first", 8: "Caf\u00e9 <scp>Wiley</scp> &amp; <i>more</i>"}
    proto, out = listing(tmp_path, "hhhhhhhh", hand_papers=8, size=9, titles=titles)
    make_hand_list(out, proto, now=NOW)
    raw = (out / "hand-list.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                              # a byte order mark, so Excel shows accents
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
    assert rows[0] == ["n", "paper_id", "doi", "journal", "year", "title", "pdf_url", "article_page"]
    by_title = {r[5] for r in rows[1:]}
    assert by_title == {"'=HYPERLINK(1)", "'+1 title", "'-2 title", "'@sum", 'A, "quoted" title',
                        "'\t=tab first", "'\rreturn first", "Caf\u00e9 Wiley & more"}
    assert [r[0] for r in rows[1:]] == [str(i) for i in range(1, 9)]
    assert all(not c.startswith(("=", "+", "-", "@", "\t", "\r")) for r in rows[1:] for c in r)


def test_the_page_escapes_every_text_and_holds_no_script():
    slots = [{"n": 1, "paper_id": "W1", "doi": "10.1/x", "journal_name": "J <b>", "year": "2012",
              "title": "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more", "pdf_url": 'https://h.org/a?x=1&y="2"',
              "doi_url": "https://doi.org/10.1/x"},
             {"n": 2, "paper_id": "W2", "doi": None, "journal_name": None, "year": "2013", "title": None,
              "pdf_url": "javascript:alert(1)", "doi_url": None},
             {"n": 3, "paper_id": "W3", "doi": "10.1/y", "journal_name": "J", "year": "2014", "title": "t",
              "pdf_url": "ftp://h.org/a.pdf", "doi_url": "data:text/html,x"}]
    page = hand_list_html(slots)
    low = page.lower()
    assert "<script" not in low and "javascript:" not in low and "ftp:" not in low and "data:" not in low
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in page and "J &lt;b&gt;" in page
    assert 'href="https://h.org/a?x=1&amp;y=&quot;2&quot;"' in page
    assert page.count('rel="noopener noreferrer"') == 2 and page.count("<a ") == 2
    assert 'href="https://doi.org/10.1/x"' in page
    assert page.count("<tr>") == 4                                         # the header row and three papers
    assert " src=" not in low and "<link" not in low and "http-equiv" not in low


def test_the_page_shows_a_title_as_plain_text_without_its_markup():
    slot = {"n": 1, "paper_id": "W1", "doi": None, "journal_name": "J", "year": "2012",
            "title": "<scp>Wiley</scp> and <i>more</i> &amp; Caf&eacute;", "pdf_url": "https://h.org/a", "doi_url": None}
    page = hand_list_html([slot])
    assert "<td>Wiley and more &amp; Caf\u00e9</td>" in page and "&lt;scp&gt;" not in page and "&amp;amp;" not in page


def test_the_page_starts_with_plain_instructions(tmp_path):
    proto, out = listing(tmp_path, "hhhhhh", hand_papers=2, size=4)
    make_hand_list(out, proto, now=NOW)
    page = read(out, "hand-list.html")
    top = page[: page.index("<table")].lower()
    for words in ("do not let the program download", "pdf", "one new, empty folder", "any file names",
                  "article page", "say which folder they are in"):
        assert words in top
    assert page.startswith("<!DOCTYPE html>") and 'charset="utf-8"' in page.lower()


def test_the_command_prints_the_count_and_the_hosts(tmp_path, capsys):
    proto, out = listing(tmp_path, "hhhhhh", hand_papers=3, size=4)
    assert main(["corpus-hand-list", str(out), "--protocol", str(proto)]) == 0
    text = capsys.readouterr().out
    assert "hand slots: 3" in text and "h.org: 3" in text and "hand-list.html" in text


def test_a_harvest_made_for_other_rules_is_refused(tmp_path, capsys):
    proto, out = listing(tmp_path, "hhhhhh", hand_papers=2, size=4)
    (out / "candidates.jsonl").write_bytes((out / "candidates.jsonl").read_bytes() + b"\n")
    assert main(["corpus-hand-list", str(out), "--protocol", str(proto)]) == 2
    assert not (out / "hand-list.json").exists()


# ---------------------------------------------------------------- the import
import re
from table_check.corpus import run as corpus_run
from table_check.corpus.licence import pdf_text
from table_check.corpus.handlist import import_hand
from table_check.corpus.run import download_sample, load_record, verify_corpus
from table_check.corpus.sample import CorpusChanged
from tests.corpus.test_hand_download import build, go

CC_BY = "This article is licensed under a Creative Commons Attribution 4.0 International License."


def make_pdf(pages):
    """A small real PDF: one list of text lines for each page (Helvetica, no outside file, no renderer)."""
    objs = {1: "<< /Type /Catalog /Pages 2 0 R >>",
            2: f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>",
            3: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    for i, lines in enumerate(pages):
        ops = "BT /F1 11 Tf 14 TL 50 740 Td " + " ".join(
            "(" + t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*" for t in lines) + " ET"
        objs[4 + 2 * i] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
                           "/Resources << /Font << /F1 3 0 R >> >> >>")
        objs[5 + 2 * i] = f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream"
    data, offs = b"%PDF-1.4\n", {}
    for k in sorted(objs):
        offs[k] = len(data)
        data += f"{k} 0 obj\n{objs[k]}\nendobj\n".encode("latin-1")
    xref = len(data)
    data += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    data += b"".join(f"{offs[k]:010d} 00000 n \n".encode() for k in sorted(objs))
    return data + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


def article(*dois, licence=CC_BY, title="An article"):
    return make_pdf([[title, *[f"https://doi.org/{d}." for d in dois], licence]])


def doi_of(pid): return f"10.9999/{pid.lower()}"
def title_of(pid): return f"The long road to desistance: study {pid}"


def art(pid, *more, **kw):
    """A PDF whose first page prints the paper's title and DOI (and any more DOIs)."""
    kw.setdefault("title", title_of(pid))
    return article(doi_of(pid), *more, **kw)


def setup(tmp_path, monkeypatch, pattern="hhhheeee", hand_papers=3, size=5, title_of=title_of):
    """A drawn sample under hand rules, the real PDF reader, and an empty folder for the saved files."""
    b = build(tmp_path, monkeypatch, pattern, hand_papers=hand_papers, size=size, title_of=title_of)
    monkeypatch.setattr(corpus_run, "pdf_text", pdf_text)
    b.slots = [p for p in b.order if b.urls[p].startswith("https://h.org/")][:hand_papers]
    b.other = [p for p in b.order if p not in b.slots]
    b.folder = tmp_path / "saved"
    b.folder.mkdir()
    b.args = [str(b.out), str(b.folder), "--protocol", str(b.proto), "--record", str(b.rec)]
    return b


def save(b, name, data): (b.folder / name).write_bytes(data); return name
def run_import(b, now=NOW): return import_hand(b.out, b.folder, b.proto, b.rec, now=now)
def marker_of(b, pid): return json.loads(read(b.out, f"downloads/{pid}.json"))
def results(s): return {r.name: r for r in s.results}


def test_a_file_with_any_name_is_matched_by_its_doi_and_filed_with_its_marker(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    data = article(doi_of(pid).upper(), title=title_of(pid))
    save(b, "s0000-0000(12)00001-x (1).PDF", data)
    s = run_import(b)
    r = results(s)["s0000-0000(12)00001-x (1).PDF"]
    assert (r.paper_id, r.status, r.finding) == (pid, "imported", "confirmed")
    assert (b.out / "pdf" / f"{pid}.pdf").read_bytes() == data
    assert marker_of(b, pid) == {
        "paper_id": pid, "url": b.urls[pid], "retrieved_utc": "2026-12-14T08:00:00Z", "outcome": "ok",
        "http_status": None, "content_type": "application/pdf", "final_host": None, "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(), "file": f"pdf/{pid}.pdf", "source": "hand",
        "imported_from": "s0000-0000(12)00001-x (1).PDF", "matched_by": "doi+title"}
    lic = json.loads(read(b.out, f"licence/{pid}.json"))
    assert lic == {"paper_id": pid, "licence_pdf": ["cc-by"], "licence_finding": "confirmed"}
    assert not s.refused and s.imported == 1 and not list(b.out.rglob(".tmp-*"))


def test_the_doi_may_sit_on_the_second_page_but_not_the_third(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    save(b, "two.pdf", make_pdf([["Front"], [f"doi:{doi_of(b.slots[0])}, cited", title_of(b.slots[0]), CC_BY]]))
    save(b, "three.pdf", make_pdf([["Front"], ["Second"], [doi_of(b.slots[1]), title_of(b.slots[1])]]))
    r = results(run_import(b))
    assert r["two.pdf"].paper_id == b.slots[0] and r["two.pdf"].status == "imported"
    assert r["three.pdf"].status == "refused" and r["three.pdf"].paper_id is None


def test_a_file_named_for_its_paper_id_without_a_doi_is_matched_by_name(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[1]
    save(b, f"{pid}.pdf", make_pdf([["No identifier on this page", CC_BY]]))
    save(b, f"{b.slots[2]}.pdf", b"%PDF-1.4\nnot readable at all\n")          # its text cannot be read: name only
    r = results(run_import(b))
    assert (r[f"{pid}.pdf"].paper_id, r[f"{pid}.pdf"].status) == (pid, "imported")
    assert r[f"{b.slots[2]}.pdf"].status == "imported" and r[f"{b.slots[2]}.pdf"].finding == "pdf_unreadable"
    assert json.loads(read(b.out, f"licence/{b.slots[2]}.json"))["licence_finding"] == "pdf_unreadable"


def test_a_file_matching_no_slot_is_refused_with_what_to_do(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    save(b, "other.pdf", art(b.other[0], "10.1234/unrelated"))     # a paper that is not a slot
    save(b, "blank.pdf", article())
    save(b, "W999.pdf", article())                                              # named like a paper that is not listed
    s = run_import(b)
    for name in ("other.pdf", "blank.pdf", "W999.pdf"):
        r = results(s)[name]
        assert r.status == "refused" and r.paper_id is None
        assert "no listed paper's DOI or title on its first two pages" in r.reason
        assert 'rename it to its name in the list\'s "Name if asked" column, such as W123.pdf, and import again' in r.reason
    assert s.imported == 0 and s.refused == 3 and not (b.out / "pdf").exists()


def test_a_file_with_the_dois_of_two_slots_is_refused_unless_it_is_named_for_one(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    a, c = b.slots[0], b.slots[1]
    both = make_pdf([[title_of(a), title_of(c), doi_of(a), doi_of(c), CC_BY]])
    save(b, "both.pdf", both)
    r = results(run_import(b))["both.pdf"]
    assert r.status == "refused" and "matches more than one paper" in r.reason
    assert "rename it" in r.reason and not (b.out / "downloads").exists()
    save(b, f"{c}.pdf", both)
    r = results(run_import(b))[f"{c}.pdf"]
    assert (r.status, r.paper_id, r.matched_by) == ("imported", c, "name+doi+title")


def test_a_pdf_that_is_not_a_pdf_and_one_that_is_too_large_are_refused(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    save(b, "page.pdf", b"<html><body>Sign in to read " + doi_of(b.slots[0]).encode() + b"</body></html>")
    save(b, "big.pdf", art(b.slots[1]))
    monkeypatch.setattr(handlist, "MAX_PDF_BYTES", 100)
    save(b, "small.pdf", b"%PDF-1")
    r = results(run_import(b))
    assert r["page.pdf"].status == "refused" and "not a PDF (perhaps a web page saved as .pdf)" in r["page.pdf"].reason
    assert "Article page" in r["page.pdf"].reason
    assert r["big.pdf"].status == "refused" and "too large" in r["big.pdf"].reason
    assert r["small.pdf"].status == "refused" and "no listed paper" in r["small.pdf"].reason     # a PDF header only
    assert not (b.out / "pdf").exists()


def test_two_different_files_for_one_slot_are_both_refused_and_name_each_other(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    save(b, "a.pdf", art(pid))
    save(b, "b.pdf", art(pid, licence=CC_BY + " Another copy."))
    save(b, "c.pdf", art(pid))
    r = results(run_import(b))
    for n in ("a.pdf", "b.pdf", "c.pdf"):
        assert r[n].status == "refused" and r[n].paper_id == pid
        assert r[n].reason == f"two different files for {pid}: a.pdf, b.pdf, c.pdf; keep the article's PDF and import again"
    assert not (b.out / "pdf").exists() and not (b.out / "downloads").exists()


def test_two_identical_files_for_one_slot_file_one_and_say_the_other_is_the_same_file(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    data = art(pid)
    save(b, "a.pdf", data)
    save(b, "c.pdf", data)
    r = results(run_import(b))
    assert r["a.pdf"].status == "imported" and r["c.pdf"].status == "unchanged"
    assert "the same file" in r["c.pdf"].note and marker_of(b, pid)["imported_from"] == "a.pdf"


def test_a_slot_already_filed_in_an_earlier_run_keeps_its_old_answers(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    save(b, "a.pdf", art(pid))
    run_import(b)
    save(b, "b.pdf", art(pid, licence=CC_BY + " Another copy."))
    r = results(run_import(b))
    assert r["a.pdf"].status == "unchanged"
    assert r["b.pdf"].status == "refused" and "already has another PDF" in r["b.pdf"].reason


def test_the_same_file_again_is_unchanged_and_writes_nothing(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    save(b, "x.pdf", art(pid))
    run_import(b)
    before = {p: p.read_bytes() for p in b.out.rglob("*") if p.is_file() and p.name != "run.lock"}
    later = lambda: dt.datetime(2026, 12, 15, tzinfo=dt.timezone.utc)
    s = run_import(b, now=later)
    assert results(s)["x.pdf"].status == "unchanged" and s.unchanged == 1 and s.imported == 0 and not s.refused
    assert {p: p.read_bytes() for p in b.out.rglob("*") if p.is_file() and p.name != "run.lock"} == before


def test_other_bytes_for_a_paper_that_already_has_a_pdf_are_refused(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    save(b, "x.pdf", art(pid))
    run_import(b)
    save(b, "x.pdf", art(pid, licence=CC_BY + " Replaced."))
    r = results(run_import(b))["x.pdf"]
    assert r.status == "refused" and "already has another PDF" in r.reason
    assert marker_of(b, pid)["sha256"] != hashlib.sha256((b.folder / "x.pdf").read_bytes()).hexdigest()


def test_a_scripted_download_already_stored_for_a_slot_is_not_replaced(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    old = art(pid, title="Fetched by the program")
    (b.out / "pdf").mkdir(); (b.out / "downloads").mkdir()
    (b.out / "pdf" / f"{pid}.pdf").write_bytes(old)
    (b.out / "downloads" / f"{pid}.json").write_text(json.dumps({
        "paper_id": pid, "source": "script", "url": b.urls[pid], "retrieved_utc": "2026-12-01T00:00:00Z",
        "outcome": "ok", "http_status": 200, "content_type": "application/pdf", "final_host": "h.org",
        "bytes": len(old), "sha256": hashlib.sha256(old).hexdigest(), "file": f"pdf/{pid}.pdf"}), encoding="utf-8")
    save(b, "x.pdf", art(pid))
    assert "already has another PDF" in results(run_import(b))["x.pdf"].reason
    assert (b.out / "pdf" / f"{pid}.pdf").read_bytes() == old


def test_files_that_are_not_pdf_names_are_skipped_and_do_not_change_the_exit_code(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    save(b, "notes.txt", b"hello")
    save(b, "paper.pdf.crdownload", b"%PDF-1.4")
    (b.folder / "sub").mkdir()
    (b.folder / "sub" / "inside.pdf").write_bytes(art(b.slots[0]))
    save(b, "good.pdf", art(b.slots[1]))
    assert main(["corpus-import", *b.args]) == 0
    text = capsys.readouterr().out
    assert "notes.txt" in text and "skipped (not a .pdf file)" in text and "paper.pdf.crdownload" in text
    assert "inside.pdf" not in text and not (b.out / "pdf" / f"{b.slots[0]}.pdf").exists()
    assert (b.out / "pdf" / f"{b.slots[1]}.pdf").exists()


def test_files_are_taken_in_name_order_and_some_refusals_give_exit_code_5(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    save(b, "b-second.pdf", art(b.slots[1]))
    save(b, "a-first.pdf", art(b.slots[0]))
    save(b, "c-bad.pdf", b"<html>")
    assert main(["corpus-import", *b.args]) == 5
    text = capsys.readouterr().out
    assert text.index("a-first.pdf") < text.index("b-second.pdf") < text.index("c-bad.pdf")
    assert re.search(r"a-first\.pdf.*" + b.slots[0] + r".*imported", text)
    assert re.search(r"c-bad\.pdf.*refused", text)
    assert "imported: 2" in text and "refused: 1" in text
    assert (b.out / "pdf" / f"{b.slots[0]}.pdf").exists() and (b.out / "pdf" / f"{b.slots[1]}.pdf").exists()


def test_the_licence_finding_of_each_imported_paper_is_printed_and_says_whether_it_counts(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    save(b, "ok.pdf", art(b.slots[0]))
    save(b, "nc.pdf", art(b.slots[1], licence="Licensed under CC BY-NC-ND 4.0."))
    assert main(["corpus-import", *b.args]) == 0
    text = capsys.readouterr().out
    assert re.search(r"ok\.pdf.*confirmed.*counts", text) and re.search(r"nc\.pdf.*pdf_differs.*not count", text)


def test_the_text_reader_can_be_replaced(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    seen = []
    def fake(data, pages=2):
        seen.append(pages)
        return f"{title_of(b.slots[2])} see doi {doi_of(b.slots[2])}."
    monkeypatch.setattr(handlist, "pdf_first_pages_text", fake)
    save(b, "x.pdf", b"%PDF-1.4 anything")
    r = results(run_import(b))["x.pdf"]
    assert r.paper_id == b.slots[2] and r.status == "imported" and seen == [2]


def test_a_following_download_counts_the_imported_papers_and_asks_for_nothing_more(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    for i, pid in enumerate(b.slots):
        save(b, f"download ({i}).pdf", art(pid))
    assert run_import(b).imported == 3
    from table_check.corpus.fetch import FakeFetcher, FetchResult
    fake = FakeFetcher({b.urls[p]: FetchResult(200, "application/pdf", art(p), "x.org") for p in b.order})
    s = go(b, fake)
    asked = set(fake.requested)
    assert not asked & {b.urls[p] for p in b.slots}
    assert (s.hand_accepted, s.hand_pending, s.accepted, s.stopped) == (3, 0, 5, None)
    assert verify_corpus(b.out)[0] == []
    rows = {r["paper_id"]: r for r in load_record(b.out)}
    assert all(rows[p]["accepted"] and rows[p]["licence_finding"] == "confirmed" for p in b.slots)


def test_a_slot_with_no_file_stays_pending_and_the_summary_says_so(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    save(b, "x.pdf", art(b.slots[0]))
    assert main(["corpus-import", *b.args]) == 0
    text = capsys.readouterr().out
    assert "2 of 3 hand papers still need a PDF" in text and b.slots[1] in text and b.slots[2] in text
    assert "corpus-download" in text


def test_a_list_made_under_other_inputs_makes_the_import_refuse_before_reading_any_file(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    make_hand_list(b.out, b.proto, now=NOW)
    assert run_import(b).refused == 0                                          # the list agrees with the sample
    data = json.loads(read(b.out, "hand-list.json"))
    data["slots"][0]["paper_id"] = b.other[0]
    (b.out / "hand-list.json").write_text(json.dumps(data), encoding="utf-8")
    save(b, "x.pdf", art(b.slots[0]))
    read_files = []
    monkeypatch.setattr(handlist, "pdf_first_pages_text", lambda *a, **k: read_files.append(a) or "")
    assert main(["corpus-import", *b.args]) == 2
    err = capsys.readouterr().err
    assert "hand list" in err and "corpus-hand-list" in err and read_files == []
    assert not (b.out / "pdf").exists()


def test_a_list_in_another_order_is_refused_too(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    make_hand_list(b.out, b.proto, now=NOW)
    data = json.loads(read(b.out, "hand-list.json"))
    data["slots"].reverse()
    (b.out / "hand-list.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CorpusChanged):
        run_import(b)


def test_the_import_is_refused_without_a_hand_table_a_sample_or_a_folder(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    assert main(["corpus-import", str(b.out), str(tmp_path / "nowhere"), "--protocol", str(b.proto),
                 "--record", str(b.rec)]) == 2
    assert "nowhere" in capsys.readouterr().err
    (b.out / "sample.json").unlink()
    assert main(["corpus-import", *b.args]) == 2
    c = build(tmp_path / "plain", monkeypatch, "eeeeee", size=3)
    assert main(["corpus-import", str(c.out), str(b.folder), "--protocol", str(c.proto), "--record", str(c.rec)]) == 2
    assert "[hand]" in capsys.readouterr().err


def test_the_import_takes_the_run_lock(tmp_path, monkeypatch, capsys):
    from table_check import batch
    b = setup(tmp_path, monkeypatch)
    save(b, "x.pdf", art(b.slots[0]))
    lock = batch._take_lock(b.out)
    try:
        assert main(["corpus-import", *b.args]) == 2
    finally:
        lock.close()
    assert "RunInProgress" in capsys.readouterr().err and not (b.out / "pdf").exists()


def test_records_hold_file_names_and_never_paths(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    save(b, "x.pdf", art(b.slots[0]))
    make_hand_list(b.out, b.proto, now=NOW)
    run_import(b)
    for p in b.out.rglob("*.json"):
        assert str(tmp_path).replace("\\", "/") not in p.read_text(encoding="utf-8").replace("\\\\", "/")


# ---------------------------------------------------------------- fix round 1: who a saved file is
def marker_how(b, pid): return marker_of(b, pid)["matched_by"]
def with_reader(monkeypatch, text): monkeypatch.setattr(handlist, "pdf_first_pages_text", lambda d, pages=2: text)


def test_doi_and_title_together_file_the_paper_and_the_line_shows_how(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    save(b, "x.pdf", art(pid))
    assert main(["corpus-import", *b.args]) == 0
    assert marker_how(b, pid) == "doi+title"
    assert f'x.pdf: {pid} imported, matched by DOI and title: "{title_of(pid)}" (licence check: confirmed, it counts)' \
        in capsys.readouterr().out


def test_a_doi_without_the_title_is_refused_and_names_the_paper(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    save(b, "erratum.pdf", article(doi_of(pid), title="Erratum to something else"))
    r = results(run_import(b))["erratum.pdf"]
    assert r.status == "refused" and "may only cite" in r.reason and title_of(pid) in r.reason
    assert 'Name if asked' in r.reason and not (b.out / "pdf").exists()


def test_a_long_title_alone_files_the_paper_and_a_short_one_does_not(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    save(b, "x.pdf", make_pdf([[title_of(pid).upper(), CC_BY]]))
    assert results(run_import(b))["x.pdf"].matched_by == "title" and marker_how(b, pid) == "title"
    c = setup(tmp_path / "short", monkeypatch, title_of=lambda p: f"Short {p}")
    save(c, "y.pdf", make_pdf([[f"Short {c.slots[0]}", CC_BY]]))
    r = results(run_import(c))["y.pdf"]
    assert r.status == "refused" and "may only cite" in r.reason


def test_a_doi_broken_across_a_line_still_shows(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    d = doi_of(pid)
    save(b, "x.pdf", make_pdf([[title_of(pid), d[:7], d[7:], CC_BY]]))               # "10.9999" then "/w4" on the next line
    assert results(run_import(b))["x.pdf"].matched_by == "doi+title"


def test_a_doi_with_a_unicode_dash_or_hidden_characters_shows(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[1]
    from table_check.corpus.handlist import doi_shown
    from table_check.corpus.licence import _normalise
    assert doi_shown(_normalise("DOI 10.1016/j.x\u2010y\u200b.2020"), "10.1016/j.x-y.2020")
    with_reader(monkeypatch, f"{title_of(pid)}\ndoi 10.9999/\u200b{pid.lower()}\u2011")
    save(b, "x.pdf", b"%PDF-1.4 anything")
    r = results(run_import(b))["x.pdf"]
    assert (r.paper_id, r.matched_by) == (pid, "doi+title")


def test_a_doi_that_is_the_start_of_a_longer_one_does_not_show():
    from table_check.corpus.handlist import doi_shown
    assert not doi_shown("see 10.9999/w1x and 10.9999/w1-2 and 10.9999/w1.2 and 10.9999/w1/a", "10.9999/w1")
    assert not doi_shown("a110.9999/w1", "10.9999/w1")
    assert doi_shown("see (10.9999/W1). Next", "10.9999/w1") and doi_shown("doi:10.9999/w1, cited", "10.9999/w1")
    assert doi_shown("10.9999/w1.", "10.9999/w1") and doi_shown("10.9999/\nw1", "10.9999/w1")
    assert not doi_shown("10.9999/\n\nw1", "10.9999/w1") and not doi_shown("x", None)


def test_one_papers_doi_and_title_win_over_another_papers_citation(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    a, c = b.slots[0], b.slots[1]
    save(b, "x.pdf", art(a, doi_of(c)))
    r = results(run_import(b))["x.pdf"]
    assert (r.paper_id, r.matched_by) == (a, "doi+title") and not (b.out / "pdf" / f"{c}.pdf").exists()


def test_two_papers_with_both_are_refused_naming_them(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    a, c = b.slots[0], b.slots[1]
    save(b, "both.pdf", make_pdf([[title_of(a), title_of(c), doi_of(a), doi_of(c)]]))
    r = results(run_import(b))["both.pdf"]
    assert r.status == "refused" and "matches more than one paper" in r.reason and a in r.reason and c in r.reason
    assert title_of(c) in r.reason


def test_a_file_named_for_a_paper_is_checked_against_what_its_pages_show(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    n, o, k = b.slots
    save(b, f"{n}.pdf", make_pdf([[title_of(n), CC_BY]]))                              # its own title
    assert results(run_import(b))[f"{n}.pdf"].matched_by == "name+title"
    save(b, f"{o}.pdf", art(k))                                                        # another paper's DOI and title
    r = results(run_import(b))[f"{o}.pdf"]
    assert r.status == "refused" and k in r.reason and title_of(k) in r.reason and f"rename the file to {k}.pdf" in r.reason
    assert not (b.out / "pdf" / f"{o}.pdf").exists() and not (b.out / "pdf" / f"{k}.pdf").exists()
    save(b, f"{o}.pdf", make_pdf([[doi_of(k), CC_BY]]))                                # another paper's DOI only
    r = results(run_import(b))[f"{o}.pdf"]
    assert r.status == "refused" and f"the DOI and title of {o} do not show" in r.reason and k in r.reason
    save(b, f"{o}.pdf", art(o))
    assert results(run_import(b))[f"{o}.pdf"].matched_by == "name+doi+title"
    save(b, f"{k}.pdf", make_pdf([[doi_of(k), "no title", CC_BY]]))
    assert results(run_import(b))[f"{k}.pdf"].matched_by == "name+doi"


def test_a_named_file_that_shows_nothing_is_filed_by_name_with_a_warning_line(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    n, o, k = b.slots
    save(b, f"{n}.pdf", make_pdf([["Nothing useful here", CC_BY]]))
    save(b, f"{o}.pdf", b"%PDF-1.4 unreadable body")
    assert main(["corpus-import", *b.args]) == 0
    text = capsys.readouterr().out
    assert marker_how(b, n) == "name" and marker_how(b, o) == "name"
    assert "filed by its name alone: its first two pages show neither its DOI nor its title; check that it is the right file" in text
    assert "filed by its name alone: its text could not be read; check that it is the right file" in text


def test_a_title_with_an_accent_a_curly_quote_and_a_tag_matches_plain_page_text(tmp_path, monkeypatch):
    fancy = lambda pid: f"<i>Caf\u00e9</i> patrons\u2019 views of desistance &amp; crime in the long run {pid}"
    b = setup(tmp_path, monkeypatch, title_of=fancy)
    pid = b.slots[0]
    save(b, "x.pdf", make_pdf([[f"Cafe patrons views of desistance & crime in the long run {pid}", CC_BY]]))
    r = results(run_import(b))["x.pdf"]
    assert (r.status, r.matched_by) == ("imported", "title")


def test_the_page_has_a_name_column_and_a_sentence_about_it(tmp_path):
    proto, out = listing(tmp_path, "hhhhhh", hand_papers=2, size=4)
    make_hand_list(out, proto, now=NOW)
    page = read(out, "hand-list.html")
    ids = [x["paper_id"] for x in json.loads(read(out, "hand-list.json"))["slots"]]
    assert "<th>Name if asked</th>" in page and all(f"<td>{p}.pdf</td>" in page for p in ids)
    assert 'rename the file to the name in the "Name if asked" column' in page.replace("&quot;", '"')


def test_a_damaged_slot_marker_or_licence_record_stops_the_run_with_nothing_written(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    save(b, "x.pdf", art(b.slots[0]))
    (b.out / "downloads").mkdir()
    (b.out / "downloads" / f"{b.slots[1]}.json").write_text("{not json", encoding="utf-8")
    assert main(["corpus-import", *b.args]) == 2
    assert "CorpusChanged" in capsys.readouterr().err and not (b.out / "pdf").exists()
    (b.out / "downloads" / f"{b.slots[1]}.json").unlink()
    (b.folder / "x.pdf").rename(b.folder / "z.pdf")
    run_import(b)                                                                      # files slot 0
    (b.out / "licence" / f"{b.slots[0]}.json").write_text("[]", encoding="utf-8")
    save(b, "a.pdf", art(b.slots[2]))                                                  # read before z.pdf
    assert main(["corpus-import", *b.args]) == 2
    assert not (b.out / "pdf" / f"{b.slots[2]}.pdf").exists()
    assert not (b.out / "downloads" / f"{b.slots[2]}.json").exists()


def test_a_file_that_cannot_be_read_is_refused_while_the_others_import(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    save(b, "a-good.pdf", art(b.slots[0]))
    save(b, "b-bad.pdf", art(b.slots[1]))
    real = type(b.folder / "x").read_bytes
    def flaky(self):
        if self.name == "b-bad.pdf":
            raise PermissionError(13, "Permission denied")
        return real(self)
    monkeypatch.setattr(type(b.folder / "x"), "read_bytes", flaky)
    assert main(["corpus-import", *b.args]) == 5
    text = capsys.readouterr().out
    assert re.search(r"b-bad\.pdf: \(no paper\) refused: .*Permission denied", text)
    assert (b.out / "pdf" / f"{b.slots[0]}.pdf").exists()


def test_a_write_that_fails_refuses_that_file_and_goes_on(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    save(b, "a.pdf", art(b.slots[0]))
    save(b, "b.pdf", art(b.slots[1]))
    real = handlist.write_bytes_atomic
    def failing(path, data):
        if path.name == f"{b.slots[0]}.pdf":
            raise OSError(28, "No space left on device")
        return real(path, data)
    monkeypatch.setattr(handlist, "write_bytes_atomic", failing)
    r = results(run_import(b))
    assert r["a.pdf"].status == "refused" and "No space left" in r["a.pdf"].reason and r["b.pdf"].status == "imported"
    assert "its PDF or record could not be written" in r["a.pdf"].reason and r["a.pdf"].paper_id == b.slots[0]


def test_a_stored_refusal_is_filled_and_leftover_records_are_removed_and_said(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    (b.out / "downloads").mkdir(); (b.out / "licence").mkdir(); (b.out / "screen").mkdir()
    (b.out / "downloads" / f"{pid}.json").write_text(json.dumps({"paper_id": pid, "outcome": "http_403"}), encoding="utf-8")
    (b.out / "licence" / f"{pid}.json").write_text("{}", encoding="utf-8")
    (b.out / "screen" / f"{pid}.json").write_text("{}", encoding="utf-8")
    save(b, "x.pdf", art(pid))
    assert main(["corpus-import", *b.args]) == 0
    text = capsys.readouterr().out
    assert "removed leftover licence and screen records" in text
    assert marker_of(b, pid)["outcome"] == "ok" and not (b.out / "screen" / f"{pid}.json").exists()


def test_a_stored_pdf_that_does_not_match_its_record_is_refused(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    save(b, "x.pdf", art(pid))
    run_import(b)
    (b.out / "pdf" / f"{pid}.pdf").write_bytes(b"%PDF-1.4 changed")
    r = results(run_import(b))["x.pdf"]
    assert r.status == "refused" and "does not match its record" in r.reason


# ---------------------------------------------------------------- fix round 2
def test_a_doi_may_follow_a_letter_but_not_a_digit():
    from table_check.corpus.handlist import doi_shown
    assert doi_shown("DOI10.1007/s00000-000-0000-6", "10.1007/s00000-000-0000-6")
    assert not doi_shown("110.1007/s00000-000-0000-6", "10.1007/s00000-000-0000-6")
    assert not doi_shown("10.1007/s00000-000-0000-67", "10.1007/s00000-000-0000-6")


def test_signs_that_look_like_tags_on_the_page_do_not_delete_the_title(tmp_path, monkeypatch):
    from table_check.corpus.handlist import title_key
    assert title_key("p < .05 Big Title > 2") == "p05bigtitle2" and title_key("<i>A</i> &amp; B", markup=True) == "ab"
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    with_reader(monkeypatch, f"doi {doi_of(pid)}\np < .05 {title_of(pid)} and later n > 2")
    save(b, "x.pdf", b"%PDF-1.4 anything")
    r = results(run_import(b))["x.pdf"]
    assert (r.paper_id, r.matched_by) == (pid, "doi+title")


def test_one_pdf_is_never_filed_under_two_papers_in_one_run(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    n, o, k = b.slots
    data = make_pdf([["Nothing useful here", CC_BY]])
    save(b, f"{n}.pdf", data)
    save(b, f"{o}.pdf", data)
    r = results(run_import(b))
    first, second = sorted((r[f"{n}.pdf"], r[f"{o}.pdf"]), key=lambda x: x.name)
    assert first.status == "imported"
    assert second.status == "refused" and f'the same file is already filed as {first.paper_id} ("{title_of(first.paper_id)}")' in second.reason
    assert "keep one copy and import again" in second.reason
    assert not (b.out / "pdf" / f"{second.paper_id}.pdf").exists()


def test_one_pdf_is_never_filed_under_two_papers_across_runs(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch)
    n, o, k = b.slots
    data = make_pdf([["Nothing useful here", CC_BY]])
    save(b, f"{n}.pdf", data)
    assert results(run_import(b))[f"{n}.pdf"].status == "imported"
    save(b, f"{o}.pdf", data)
    r = results(run_import(b))
    assert r[f"{n}.pdf"].status == "unchanged"
    assert r[f"{o}.pdf"].status == "refused" and f"already filed as {n}" in r[f"{o}.pdf"].reason
    assert not (b.out / "pdf" / f"{o}.pdf").exists() and not (b.out / "downloads" / f"{o}.json").exists()


# ---------------------------------------------------------------- final fix wave
def test_a_summary_never_says_every_paper_has_a_pdf_without_saying_some_do_not_count(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    for i, pid in enumerate(b.slots):
        save(b, f"{i}.pdf", art(pid, licence="Licensed under CC BY-NC-ND 4.0.") if i == 1 else art(pid))
    assert main(["corpus-import", *b.args]) == 0
    text = capsys.readouterr().out
    assert "all 3 hand papers have a PDF" in text
    assert f"1 of them do not count (licence): {b.slots[1]}" in text
    capsys.readouterr()
    assert main(["corpus-import", *b.args]) == 0                                # the same files again: still said
    assert f"1 of them do not count (licence): {b.slots[1]}" in capsys.readouterr().out


def test_a_licence_record_that_could_not_be_written_is_reported_as_filed_and_the_next_import_writes_it(tmp_path, monkeypatch, capsys):
    b = setup(tmp_path, monkeypatch)
    pid = b.slots[0]
    save(b, "x.pdf", art(pid))
    real = handlist._licence_of
    monkeypatch.setattr(handlist, "_licence_of", lambda out, c: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    assert main(["corpus-import", *b.args]) == 0
    text = capsys.readouterr().out
    line = next(l for l in text.splitlines() if l.startswith("x.pdf"))
    assert f"x.pdf: {pid} imported" in line and "refused" not in line and "(no paper)" not in line
    assert "licence check was not recorded" in line and "import again" in line
    assert (b.out / "pdf" / f"{pid}.pdf").exists() and marker_of(b, pid)["outcome"] == "ok"
    assert not (b.out / "licence" / f"{pid}.json").exists()
    monkeypatch.setattr(handlist, "_licence_of", real)
    r = results(run_import(b))["x.pdf"]
    assert r.status == "unchanged" and r.finding == "confirmed"
    assert json.loads(read(b.out, f"licence/{pid}.json"))["licence_finding"] == "confirmed"


def test_the_import_uses_the_downloads_own_list_of_accepted_findings():
    from table_check.corpus import run
    assert handlist._ACCEPTING is run._ACCEPTING


def test_the_titles_in_the_import_lines_are_plain_text(tmp_path, monkeypatch):
    b = setup(tmp_path, monkeypatch, title_of=lambda p: f"<i>The long road</i> to desistance &amp; more: study {p}")
    pid = b.slots[0]
    save(b, "x.pdf", make_pdf([[f"The long road to desistance & more: study {pid}", CC_BY]]))
    r = results(run_import(b))["x.pdf"]
    assert r.title == f"The long road to desistance & more: study {pid}"
