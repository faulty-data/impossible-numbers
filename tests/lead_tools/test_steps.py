"""The runner, with stand-ins for the rule library and the innocent readings. Everything here is invented."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from lead_tools import steps
GATES = {"sources": "agree", "recompute": "stands", "innocent": "none found", "main_claim": "linked"}
from lead_tools import schema
from lead_tools.schema import validate_lead
from tests.lead_tools.builders import lead

NOW = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
AT = "2026-12-22T10:00:00+00:00"
STANDS, NONE = "stands: 1 of 1 claims; cannot tell: 0", "none found for 1 of 1 standing claims; blocked: 0"
SENTENCE = "Outcome A was significantly higher (AOR 1.19)"
XML = (f"<article><front><article-meta><abstract><p>{SENTENCE}</p></abstract></article-meta></front>"
       "<body><p>AOR 1.19; 95% CI 0.84–1.69</p><p>p = .016</p></body></article>")
PDF = f"{SENTENCE}\nAOR 1.19; 95% CI 0.84–1.69\np = .016\n"
OLD = {"result": "as printed", "at": "2026-12-20T09:00:00+00:00", "by": "owner"}
ROOT = Path(__file__).resolve().parents[2]


def made(claims=1):
    d = lead(main_claim={"where": "abstract", "quote": SENTENCE})
    d["paper"]["doi"] = "10.0000/example.1"
    d["claims"] = d["claims"] * claims
    d["status"] = {"owner_page_check": dict(OLD), "reread": {"result": "agrees", "at": OLD["at"], "by": "code"}}
    return d


def checker(*answers):
    left = list(answers)

    def check(rule, inputs, quotes):
        assert rule == "ratio-interval-p" and inputs["p"]["value"] == 0.016 and len(quotes) == 2
        return SimpleNamespace(answer=left.pop(0), why="An invented reason.")

    return check


def reading(answer="clean", **changes):
    return {"answer": answer, "blocking": ["the interval is at 99%"] if answer == "blocked" else [],
            "would_fit_if": [], "not_tried_by_code": [], **changes}


def no_fetch(url):
    raise AssertionError("the network is used only with --notices")


def run(d, **kw):
    kw = dict(dict(xml=XML, pdf_text=PDF, now=NOW, check=checker("stands"),
                   innocent=lambda claim: reading(), fetch=no_fetch), **kw)
    return steps.run_steps(d, **kw)


def entry(result):
    return {"result": result, "at": AT, "by": "code"}


def test_a_full_run_records_each_step_and_touches_nothing_else():
    d = made()
    out, lines = run(d)
    assert out["status"] == {"owner_page_check": OLD, "reread": d["status"]["reread"], "sources": entry("agree"),
                             "recompute": entry(STANDS), "innocent": entry(NONE),
                             "main_claim": entry("linked")}
    assert lines == ["sources: agree", f"recompute: {STANDS}", f"innocent: {NONE}", "main_claim: linked",
                     "notices: not run: --notices not given"]
    assert d == made() and validate_lead(out) == []
    assert out["claims_sha256"] == schema.claims_checksum(d["claims"])
    assert out["claim_results"] == [{"recompute": "stands", "why": "An invented reason.", "innocent": "clean",
                                     "blocking": [], "would_fit_if": [], "not_tried_by_code": []}]
    assert all(out["status"][s]["result"].startswith(GATES[s])
               for s in ("sources", "recompute", "innocent", "main_claim"))


def test_a_claim_that_fits_keeps_the_gate_open_and_only_standing_claims_link():
    out, lines = run(made(3), check=checker("fits", "stands", "cannot tell"))
    assert out["status"]["recompute"] == entry("mixed: 1 stand, 1 fit, 1 cannot tell")
    assert out["status"]["main_claim"] == entry("linked")
    out, _ = run(made(2), check=checker("fits", "cannot tell"))
    assert out["status"]["recompute"]["result"] == "mixed: 0 stand, 1 fit, 1 cannot tell"
    assert out["status"]["main_claim"]["result"] == "not linked by code: no claim stands"


def test_rows_that_cannot_be_told_do_not_keep_the_gate_shut():
    out, _ = run(made(3), check=checker("cannot tell", "stands", "stands"))
    assert out["status"]["recompute"] == entry("stands: 2 of 3 claims; cannot tell: 1")
    assert [r["innocent"] for r in out["claim_results"]] == ["not tried", "clean", "clean"]
    out, _ = run(made(2), check=checker("cannot tell", "cannot tell"))
    assert out["status"]["recompute"]["result"] == "mixed: 0 stand, 0 fit, 2 cannot tell"
    assert out["status"]["innocent"]["result"] == "not tried: no claim stands"


def test_blocked_claims_are_recorded_and_do_not_link():
    left = [reading("blocked"), reading(would_fit_if=["columns shifted by one place"])]
    out, _ = run(made(2), check=checker("stands", "stands"), innocent=lambda claim: left.pop(0))
    assert out["status"]["innocent"] == entry("none found for 1 of 2 standing claims; blocked: 1")
    assert [r["blocking"] for r in out["claim_results"]] == [["the interval is at 99%"], []]
    assert out["claim_results"][1]["would_fit_if"] == ["columns shifted by one place"]
    out, _ = run(made(), innocent=lambda claim: reading("blocked"))
    assert out["status"]["innocent"] == entry("found: the interval is at 99%")
    assert out["status"]["main_claim"]["result"] == "not linked by code: no claim that stands is clean"


def test_the_real_library_end_to_end():
    d = made()
    d["claims"][0]["inputs"] = {"low": {"value": 0.84, "quote": 0}, "high": {"value": 1.69, "quote": 0},
                                "p": {"value": 0.016, "quote": 1}, "estimate": {"value": 1.19, "quote": 0}}
    out, _ = run(d, check=None, innocent=None)
    assert out["status"]["recompute"]["result"].startswith("stands: 1 of 1")
    assert out["claim_results"][0]["innocent"] == "clean"
    assert "the interval is at 99%" in out["claim_results"][0]["would_fit_if"]      # the quote prints 95% CI
    assert "0.84 to 1.69" in out["claim_results"][0]["why"]


def test_without_pdf_text_step_a_is_not_run():
    out, lines = run(made(), pdf_text=None)
    assert "sources" not in out["status"]
    assert lines[0] == "sources: not run: no PDF text"


@pytest.mark.parametrize("missing", [("rules",), ("innocent",), ("rules", "innocent")])
def test_a_missing_rule_library_is_reported_and_not_recorded(monkeypatch, missing):
    import lead_tools
    for name in missing:
        monkeypatch.setitem(sys.modules, f"lead_tools.{name}", None)      # makes the import raise ImportError
        monkeypatch.delattr(lead_tools, name, raising=False)
    kw = {}
    if "rules" in missing:
        kw["check"] = None
    if "innocent" in missing:
        kw["innocent"] = None
    d = made()
    d["claim_results"] = [{"recompute": "stands", "why": "An earlier run.", "innocent": "clean", "blocking": [],
                           "would_fit_if": [], "not_tried_by_code": []}]
    out, lines = run(d, **kw)
    for name, step in (("rules", "recompute"), ("innocent", "innocent")):
        if name in missing:
            assert step not in out["status"]
            assert f"{step}: not run: rule library not installed" in lines
    assert "claim_results" not in out                       # and those of an earlier run are dropped
    if "rules" in missing:
        assert out["status"]["main_claim"]["result"] == "linked (recompute not run)"


def test_notices_runs_only_when_asked():
    asked = []

    def fetch(url):
        asked.append(url)
        return 500, ""

    out, lines = run(made(), notices=True, fetch=fetch)
    assert len(asked) == 3
    assert out["status"]["notices"]["result"].startswith("could not check")
    assert out["status"]["notices"]["at"] == AT


def test_an_invalid_lead_is_refused_before_anything_runs():
    d = made()
    del d["claims"]
    with pytest.raises(steps.Refused, match="not valid"):
        run(d, check=None)


def test_a_result_that_would_make_the_file_invalid_is_refused():
    with pytest.raises(steps.Refused, match="would not be valid"):
        run(made(), innocent=lambda claim: reading("maybe"))


# --- the command line

@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(steps, "_library", lambda name, attribute: {
        "check": lambda rule, inputs, quotes: SimpleNamespace(answer="stands", why="An invented reason."),
        "claim_result": lambda claim: reading(), "summary": lambda results: NONE}[attribute])
    lead_file, xml_file, txt = tmp_path / "lead.json", tmp_path / "paper.xml", tmp_path / "paper.txt"
    lead_file.write_text(json.dumps(made()), encoding="utf-8")
    xml_file.write_text(XML, encoding="utf-8")
    txt.write_text(PDF, encoding="utf-8")
    return lead_file, xml_file, txt


def test_the_cli_writes_the_status_back(files, capsys):
    lead_file, xml_file, txt = files
    args = [str(lead_file), "--xml", str(xml_file), "--pdf-text", str(txt), "--now", "2026-12-22T11:00:00+01:00"]
    assert steps.main(args) == 0
    written = json.loads(lead_file.read_text(encoding="utf-8"))
    assert written["status"]["sources"] == entry("agree")
    assert written["status"]["owner_page_check"] == OLD
    assert written["claim_results"][0]["innocent"] == "clean"
    assert "0.84–1.69" in lead_file.read_text(encoding="utf-8")
    assert len(capsys.readouterr().out.splitlines()) == 5
    assert sorted(p.name for p in lead_file.parent.iterdir()) == ["lead.json", "paper.txt", "paper.xml"]


@pytest.mark.parametrize("content", ["not json", "[]", "{}"])
def test_the_cli_leaves_a_file_it_cannot_use_as_it_was(files, content, capsys):
    lead_file, xml_file, _ = files
    lead_file.write_text(content, encoding="utf-8")
    assert steps.main([str(lead_file), "--xml", str(xml_file)]) == 1
    assert lead_file.read_text(encoding="utf-8") == content
    assert "nothing written" in capsys.readouterr().err


def test_the_cli_refuses_a_lead_inside_this_repository(files, capsys):
    _, xml_file, _ = files
    inside = ROOT / "lead_tools" / "no-such-lead.json"
    assert steps.main([str(inside), "--xml", str(xml_file)]) == 1
    assert "repository" in capsys.readouterr().err
    assert not inside.exists()
