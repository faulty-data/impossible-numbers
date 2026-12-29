import json

from table_check.calib.score import CLEAN_ONE_READING, STATUS_WORDS
from table_check.card import FORBIDDEN
from table_check.verify.paper_page import paper_states, write_paper_pages


def _w(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def make(tmp_path):
    tables, run = tmp_path / "tables", tmp_path / "run"
    labels = ["1", "2", "3", "4", "5", "6", "7", "8"]
    regions = [{"pair_id": f"P1.T{n}", "label": n, "cut": "ok"} for n in labels]
    regions[7]["cut"] = "cut_failed"
    _w(tables / "regions" / "P1.json", {"paper_id": "P1", "tables": regions})
    _w(tables / "regions" / "P2.json", {"paper_id": "P2", "tables": [{"pair_id": "P2.T1", "label": "1", "cut": "ok"}]})
    route = lambda n, **kw: _w(tables / "routes" / f"P1.T{n}.json",
                               {"pair_id": f"P1.T{n}", "attempts": 1, **kw})
    route("1", kind="other", forwarded=False)
    route("2", kind=None, forwarded=False)
    route("3", kind="regression", forwarded=True)                    # forwarded, no outcome
    route("4", kind="regression", forwarded=True)                    # clean
    route("5", kind="regression", forwarded=True)                    # flags, verified
    route("6", kind="regression", forwarded=True)                    # flags, not verified
    route("7", kind=None, forwarded=True, no_text_layer=True)        # no text layer, clean
    out = lambda n, status, flags=(): _w(run / "outcomes" / f"P1.T{n}.json",
                                         {"paper_id": "P1", "table_id": f"T{n}", "status": status,
                                          "flags": [{"flag_id": f} for f in flags]})
    out("4", "clean")
    out("5", "flags", ["f5"])
    out("6", "flags", ["f6"])
    out("7", "clean")
    _w(run / "verified" / "f5.json", {"flag_id": "f5", "tier": 1})
    return tables, run


def by_id(states):
    return {s["table_id"]: s for s in states}


def test_paper_page_lists_every_table_with_its_state(tmp_path):
    tables, run = make(tmp_path)
    states = paper_states(tables, run, "P1")
    assert [s["table_id"] for s in states] == [f"P1.T{n}" for n in range(1, 9)]
    s = by_id(states)
    assert s["P1.T1"]["state"] == "not checked (routed as other)"
    assert s["P1.T2"]["state"] == "not checked (routing reply unreadable)"
    assert s["P1.T3"]["state"] == "not checked (not read)"
    assert s["P1.T4"]["state"] == STATUS_WORDS["clean"] == "checked, no alarm raised"
    assert s["P1.T5"]["state"] == STATUS_WORDS["flags"]
    assert s["P1.T5"]["flags"] == [{"flag_id": "f5", "tier": "1"}]
    assert s["P1.T6"]["flags"] == [{"flag_id": "f6", "tier": "not verified"}]
    assert s["P1.T7"]["state"] == STATUS_WORDS["clean"] + "; forwarded to the readers without routing (no text layer)"
    assert s["P1.T8"]["state"].startswith("not checked")
    assert write_paper_pages(tables, run) == 2
    page = json.loads((run / "papers" / "P1.json").read_text(encoding="utf-8"))
    assert page["paper_id"] == "P1" and page["tables"] == states
    html = (run / "papers" / "P1.html").read_text(encoding="utf-8")
    assert "not checked (routed as other)" in html and "f5" in html and "not verified" in html


def test_no_table_is_left_off(tmp_path):
    tables, run = make(tmp_path)
    write_paper_pages(tables, run)
    for paper, n in (("P1", 8), ("P2", 1)):
        page = json.loads((run / "papers" / f"{paper}.json").read_text(encoding="utf-8"))
        regions = json.loads((tables / "regions" / f"{paper}.json").read_text(encoding="utf-8"))["tables"]
        assert len(page["tables"]) == len(regions) == n
    # no table is called passing without an outcome
    p2 = paper_states(tables, run, "P2")[0]
    assert p2["state"].startswith("not checked") and "no alarm" not in p2["state"]


def test_paper_page_holds_no_us_screen(tmp_path):
    tables, run = make(tmp_path)
    for n in ("1", "4"):
        p = tables / "routes" / f"P1.T{n}.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["us_screen"] = "SECRET-US"
        d["pdf_screen"] = "SECRET-PDF"
        p.write_text(json.dumps(d), encoding="utf-8")
    write_paper_pages(tables, run)
    for ext in ("json", "html"):
        text = (run / "papers" / f"P1.{ext}").read_text(encoding="utf-8").lower()
        assert "secret" not in text and "us_screen" not in text and "pdf_screen" not in text


def test_paper_page_holds_no_forbidden_stem(tmp_path):
    tables, run = make(tmp_path)
    write_paper_pages(tables, run)
    for p in (run / "papers").iterdir():
        text = p.read_text(encoding="utf-8").lower()
        assert not any(s in text for s in FORBIDDEN)


def test_unreadable_regions_file_still_gets_a_page(tmp_path):
    tables, run = make(tmp_path)
    write_paper_pages(tables, run)
    (tables / "regions" / "P2.json").write_text("{not json", encoding="utf-8")
    assert write_paper_pages(tables, run) == 2
    page = json.loads((run / "papers" / "P2.json").read_text(encoding="utf-8"))
    assert [t["state"] for t in page["tables"]] == ["not checked (the list of the paper's tables could not be read)"]
    assert "could not be read" in (run / "papers" / "P2.html").read_text(encoding="utf-8")


def test_malformed_entry_gets_its_own_row(tmp_path):
    tables, run = make(tmp_path)
    _w(tables / "regions" / "P2.json", {"paper_id": "P2", "tables": [
        {"label": "1", "cut": "ok"}, {"pair_id": "P2.T2", "label": "2", "cut": "ok"}]})
    states = paper_states(tables, run, "P2")
    assert len(states) == 2
    assert states[0]["state"] == "not checked (this table's entry could not be read)"
    assert states[1]["table_id"] == "P2.T2"


def test_corrupt_routes_file_is_not_called_not_routed(tmp_path):
    tables, run = make(tmp_path)
    (tables / "routes" / "P1.T4.json").write_text("{bad", encoding="utf-8")     # has an outcome
    (tables / "routes" / "P1.T3.json").write_text("[1]", encoding="utf-8")      # no outcome
    s = by_id(paper_states(tables, run, "P1"))
    assert s["P1.T4"]["state"] == s["P1.T3"]["state"] == "not checked (the routing record could not be read)"


def test_missing_routes_file_with_and_without_an_outcome(tmp_path):
    tables, run = make(tmp_path)
    (tables / "routes" / "P1.T4.json").unlink()
    (tables / "routes" / "P1.T3.json").unlink()
    s = by_id(paper_states(tables, run, "P1"))
    assert s["P1.T4"]["state"] == STATUS_WORDS["clean"]
    assert s["P1.T3"]["state"] == "not checked (not routed)"


def test_cut_states_are_exact(tmp_path):
    tables, run = make(tmp_path)
    _w(tables / "regions" / "P2.json", {"paper_id": "P2", "tables": [
        {"pair_id": "P2.T1", "label": "1", "cut": "too_many_parts"},
        {"pair_id": "P2.T2", "label": "2", "cut": "cut_failed"}]})
    a, b = paper_states(tables, run, "P2")
    assert a["state"] == "not checked (the table was not cut in full)"
    assert b["state"] == "not checked (the table could not be cut)"


def test_headings_count_tables_or_say_the_list_is_unknown(tmp_path):
    tables, run = make(tmp_path)
    _w(tables / "regions" / "P3.json", {"paper_id": "P3", "tables": [{"label": "1"}]})   # malformed, still an entry
    (tables / "regions" / "P4.json").write_text("{not json", encoding="utf-8")
    write_paper_pages(tables, run)
    page = lambda p, ext: (run / "papers" / f"{p}.{ext}").read_text(encoding="utf-8")
    assert "Paper P3: 1 table</h2>" in page("P3", "html") and json.loads(page("P3", "json"))["table_count"] == 1
    assert "Paper P1: 8 tables</h2>" in page("P1", "html") and json.loads(page("P1", "json"))["table_count"] == 8
    html = page("P4", "html")
    assert "Paper P4: the list of its tables could not be read</h2>" in html and "tables</h2>" not in html
    j = json.loads(page("P4", "json"))
    assert j["table_count"] is None and len(j["tables"]) == 1 and j["tables"][0]["table_id"] is None


def test_a_clean_table_with_split_flags_says_so(tmp_path):
    # I2: clean under the agreed notes, but a flag under one reading's notes: calib.score's words.
    tables, run = make(tmp_path)
    _w(run / "outcomes" / "P1.T4.json", {"paper_id": "P1", "table_id": "T4", "status": "clean", "flags": [],
                                         "split_flags": [{"check": "stars", "reading": "a"}]})
    s = by_id(paper_states(tables, run, "P1"))
    assert s["P1.T4"]["state"] == STATUS_WORDS[CLEAN_ONE_READING]
    assert s["P1.T4"]["state"] != STATUS_WORDS["clean"]
    _w(run / "outcomes" / "P1.T4.json", {"paper_id": "P1", "table_id": "T4", "status": "clean", "flags": [],
                                         "split_flags": []})
    assert by_id(paper_states(tables, run, "P1"))["P1.T4"]["state"] == STATUS_WORDS["clean"]


def test_no_text_layer_and_unreadable_outcome_states(tmp_path):
    # M2
    tables, run = make(tmp_path)
    (run / "outcomes" / "P1.T7.json").unlink()
    s = by_id(paper_states(tables, run, "P1"))
    assert s["P1.T7"]["state"] == "not checked (not read); forwarded to the readers without routing (no text layer)"
    (run / "outcomes" / "P1.T4.json").write_text("{bad", encoding="utf-8")
    s = by_id(paper_states(tables, run, "P1"))
    assert s["P1.T4"]["state"] == "not checked (the outcome record could not be read)"
    (tables / "routes" / "P1.T4.json").unlink()      # no routing file, an outcome file that cannot be read
    assert by_id(paper_states(tables, run, "P1"))["P1.T4"]["state"] == "not checked (the outcome record could not be read)"
    (run / "outcomes" / "P1.T4.json").write_text('{"paper_id": "P1"}', encoding="utf-8")   # no status
    assert by_id(paper_states(tables, run, "P1"))["P1.T4"]["state"] == "not checked (the outcome record could not be read)"


def test_a_paper_not_read_gets_a_page(tmp_path):
    # M7: cut.json names papers the cut could not read; they have no regions file.
    tables, run = make(tmp_path)
    _w(tables / "cut.json", {"papers_not_read": ["P9", "P1"]})     # P1 has a regions file: its own page stands
    assert write_paper_pages(tables, run) == 3
    j = json.loads((run / "papers" / "P9.json").read_text(encoding="utf-8"))
    assert j == {"paper_id": "P9", "table_count": None,
                 "tables": [{"table_id": None, "label": None, "flags": [],
                             "state": "not checked (the paper could not be read)"}]}
    html = (run / "papers" / "P9.html").read_text(encoding="utf-8")
    assert "Paper P9: the list of its tables could not be read</h2>" in html
    assert "not checked (the paper could not be read)" in html
    assert json.loads((run / "papers" / "P1.json").read_text(encoding="utf-8"))["table_count"] == 8
