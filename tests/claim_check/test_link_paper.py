import json

import pytest

from claim_check import link_paper
from claim_check.__main__ import main
from claim_check.link_synth import make_papers
from claim_check.linking import SYSTEM_1, SYSTEM_2
from claim_check.settings import load_settings
from table_check.llm.client import FakeClient, Reply
from table_check.llm.ledger import CallLedger
from table_check.llm.prices import Usage

S = load_settings()


def pins_file(folder, code=None, settings=None):
    """A stand-in for protocol/protocol.toml holding the [claim_check] table."""
    now = link_paper.current_pins()
    path = folder / "protocol.toml"
    path.write_text('[claim_check]\ncode_fingerprint = "%s"\nsettings_sha256 = "%s"\n'
                    % (code or now["code_fingerprint"], settings or now["settings_sha256"]), encoding="utf-8")
    return str(path)
PAPERS = make_papers(41, 10)
PLANTED = next(p for p in PAPERS if p.kind == "planted" and p.style == "header only")
CLEAN = next(p for p in PAPERS if p.kind == "clean")


def reply(paper, usage=Usage(1000, 200, 0, 0)):
    claims = [{"sentence": c.sentence, "outcome": c.outcome, "row_label": c.row_label, "test_quote": c.test_quote,
               "test_where": c.test_where, "marked_not_significant": c.marked} for c in paper.claims]
    return Reply(json.dumps({"claims": claims}), "end_turn", usage, "m")


@pytest.fixture(autouse=True)
def posted(monkeypatch):
    """The stand-in protocol file counts as frozen and posted, except where a test says otherwise."""
    seen = []
    monkeypatch.setattr(link_paper, "require_posted_protocol", lambda protocol, record: seen.append((protocol, record)))
    return seen


@pytest.fixture
def go(monkeypatch, tmp_path):
    def command(paper, script, *more, budget="5"):
        xml, client = tmp_path / "p.xml", FakeClient(script)
        xml.write_text(paper.xml, encoding="utf-8")
        monkeypatch.setattr(link_paper, "make_client", lambda: client)
        code = main(["link-paper", "--xml", str(xml), "--budget", budget, "--out", str(tmp_path / "o"),
                     "--source", "registered", "--pins", pins_file(tmp_path), *more])
        path = tmp_path / "o" / "result.json"
        return code, json.loads(path.read_text(encoding="utf-8")) if path.exists() else None, client
    return command


def test_a_planted_paper_gives_its_flag(go, tmp_path, capsys):
    code, r, client = go(PLANTED, [reply(PLANTED)] * 2)
    assert code == 0 and r["complete"] and r["calls"] == 2
    flag, = r["flags"]
    assert flag["sentence"] == PLANTED.planted_sentence and flag["test_quote"] == PLANTED.planted_quote
    assert flag["row_label"] == PLANTED.planted_row_label
    assert [q.system for q in client.sent] == [SYSTEM_1, SYSTEM_2]
    assert len(list((tmp_path / "o" / "raw").glob("*.json"))) == 2
    rows = CallLedger.read_rows(tmp_path / "o" / "calls.sqlite")
    assert len(rows) == 2 and r["spent_nano"] == sum(x["cost_nano"] for x in rows)
    out = capsys.readouterr().out
    assert "flags: 1" in out and PLANTED.planted_sentence not in out       # a lead is not printed, only filed


def test_a_clean_paper_gives_none_and_a_second_run_pays_nothing(go):
    code, r, _ = go(CLEAN, [reply(CLEAN)] * 2)
    assert code == 0 and r["flags"] == [] and r["pairs"] == len(CLEAN.claims) and r["pairs_not_flagged"]
    code, again, client = go(CLEAN, [])
    assert code == 0 and not client.sent and again["calls"] == 0 and again["flags"] == []


def test_every_drop_is_counted(go):
    code, r, _ = go(CLEAN, [reply(PLANTED), Reply("sorry", "end_turn", Usage(1, 1, 0, 0), "m")])
    assert code == 0 and r["flags"] == [] and r["replies_not_read"] == {"reply not readable": 1}
    assert sum(r["dropped"].values()) == len(PLANTED.claims)


def test_money(go, tmp_path):
    code, r, client = go(PLANTED, [], budget="0.01")
    assert code == 2 and r is None and not client.sent and not (tmp_path / "o").exists()
    code, r, client = go(PLANTED, [reply(PLANTED, Usage(1000, 450_000, 0, 0))])
    assert code == 4 and not r["complete"] and r["stopped"] == "pause" and r["flags"] == [] and len(client.sent) == 1


def test_an_api_error_stops_and_is_priced(go):
    code, r, _ = go(PLANTED, [RuntimeError("secret words")])
    assert code == 5 and r["error"] == "RuntimeError" and r["spent_nano"] > 0 and "secret" not in json.dumps(r)


def no_client():
    raise AssertionError("a client was made")


def test_dry_run_and_refusals(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(link_paper, "make_client", no_client)
    xml, bad, out = tmp_path / "p.xml", tmp_path / "bad.xml", str(tmp_path / "o")
    xml.write_text(PLANTED.xml, encoding="utf-8")
    LP = ["link-paper", "--source", "screening", "--pins", pins_file(tmp_path), "--xml"]
    bad.write_text("<a", encoding="utf-8")
    assert main([*LP, str(xml), "--dry-run"]) == 0
    said = capsys.readouterr().out
    assert "calls: 2" in said and "worst case: $" in said
    assert main([*LP, str(xml), "--out", out]) == 2 and "--budget" in capsys.readouterr().err
    assert main([*LP, str(xml), "--budget", "5"]) == 2 and "--out" in capsys.readouterr().err
    assert main([*LP, str(xml), "--budget", "lots", "--out", out]) == 2
    for path in (bad, tmp_path / "none.xml", tmp_path):
        assert main([*LP, str(path), "--budget", "5", "--out", out]) == 2
        assert main([*LP, str(path), "--dry-run"]) == 2
    assert main(["link-paper"]) == 2
    assert not (tmp_path / "o").exists()


def test_the_source_is_required_and_recorded(go, tmp_path, monkeypatch, capsys):
    code, r, _ = go(CLEAN, [reply(CLEAN)] * 2)
    assert code == 0 and r["source"] == "registered"
    now = link_paper.current_pins()
    assert r["code_fingerprint"] == now["code_fingerprint"] and r["settings_sha256"] == now["settings_sha256"]
    assert len(now["code_fingerprint"]) == 64 and len(now["settings_sha256"]) == 64
    monkeypatch.setattr(link_paper, "make_client", no_client)
    xml = tmp_path / "p.xml"
    base = ["link-paper", "--xml", str(xml), "--budget", "5", "--out", str(tmp_path / "o2"), "--pins", pins_file(tmp_path)]
    assert main(base) == 2                                   # no --source
    assert main([*base, "--source", "other"]) == 2
    assert main(["link-paper", "--xml", str(xml), "--dry-run"]) == 2
    assert not (tmp_path / "o2").exists()


def test_screening_is_recorded(go):
    code, r, _ = go(CLEAN, [reply(CLEAN)] * 2, "--source", "screening")
    assert code == 0 and r["source"] == "screening"


@pytest.mark.parametrize("which", ["code", "settings", "no table", "no file", "empty"])
def test_no_call_when_the_code_or_the_settings_differ_from_the_frozen_record(which, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(link_paper, "make_client", no_client)
    xml = tmp_path / "p.xml"
    xml.write_text(PLANTED.xml, encoding="utf-8")
    pins = {"code": lambda: pins_file(tmp_path, code="0" * 64), "settings": lambda: pins_file(tmp_path, settings="0" * 64),
            "no table": lambda: str(xml), "no file": lambda: str(tmp_path / "none.toml"),
            "empty": lambda: pins_file(tmp_path, code=" ")}[which]()
    if which == "no table":
        (tmp_path / "t.toml").write_text("[code]\n", encoding="utf-8")
        pins = str(tmp_path / "t.toml")
    code = main(["link-paper", "--xml", str(xml), "--budget", "5", "--out", str(tmp_path / "o"), "--source", "registered",
                 "--pins", pins])
    assert code == 2 and "frozen record" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_the_settings_checksum_does_not_depend_on_line_endings(tmp_path):
    a, b = tmp_path / "a.toml", tmp_path / "b.toml"
    a.write_bytes(b"[claim_check]\nx = 1\n")
    b.write_bytes(b"[claim_check]\r\nx = 1\r\n")
    assert link_paper.settings_sha256(a) == link_paper.settings_sha256(b)


@pytest.mark.parametrize("error", [link_paper.ProtocolNotFrozen("protocol file differs from its frozen record"),
                                   link_paper.ProtocolNotPosted("not posted"), OSError("x"), ValueError("x")])
def test_no_call_unless_the_protocol_file_is_the_frozen_and_posted_one(error, tmp_path, monkeypatch, capsys):
    def refuse(protocol, record):
        raise error
    monkeypatch.setattr(link_paper, "require_posted_protocol", refuse)
    monkeypatch.setattr(link_paper, "make_client", no_client)
    xml = tmp_path / "p.xml"
    xml.write_text(PLANTED.xml, encoding="utf-8")
    code = main(["link-paper", "--xml", str(xml), "--budget", "5", "--out", str(tmp_path / "o"), "--source", "registered",
                 "--pins", pins_file(tmp_path)])
    assert code == 2 and "frozen record" in capsys.readouterr().err and not (tmp_path / "o").exists()


def test_the_real_freeze_check_is_the_one_used_and_gets_the_named_files(go, posted, tmp_path, monkeypatch):
    from table_check import protocol
    assert link_paper.DEFAULT_PINS.name == "protocol.toml" and link_paper.DEFAULT_RECORD.name == "FROZEN.json"
    go(CLEAN, [reply(CLEAN)] * 2, "--record", str(tmp_path / "rec.json"))
    assert posted == [(tmp_path / "protocol.toml", tmp_path / "rec.json")]
    monkeypatch.undo()
    assert link_paper.require_posted_protocol is protocol.require_posted_protocol
    with pytest.raises(ValueError, match="frozen record"):          # a stand-in file with no record beside it
        link_paper.require_pins(pins_file(tmp_path), record_path=tmp_path / "none.json")


def test_the_settings_file_named_is_the_one_hashed_and_a_broken_one_is_a_refusal(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(link_paper, "make_client", no_client)
    xml, other = tmp_path / "p.xml", tmp_path / "other.toml"
    xml.write_text(PLANTED.xml, encoding="utf-8")
    other.write_bytes(link_paper.DEFAULT_PROTOCOL.read_bytes() + b"\n# changed\n")
    base = ["link-paper", "--xml", str(xml), "--budget", "5", "--out", str(tmp_path / "o"), "--source", "registered",
            "--pins", pins_file(tmp_path)]
    assert main([*base, "--protocol", str(other)]) == 2 and "settings differ" in capsys.readouterr().err
    other.write_text("[claim_check", encoding="utf-8")
    for bad in (other, tmp_path / "none.toml", tmp_path):
        assert main([*base, "--protocol", str(bad)]) == 2
    assert not (tmp_path / "o").exists()
