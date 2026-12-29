# tests/reading/test_transcribe_tables.py
import json
import pytest
from table_check.llm.budget import Budget
from table_check.llm.client import FakeClient, ImageBlock, Reply, TextBlock
from table_check.llm.ledger import CallLedger
from table_check.llm.models import ReaderModels
from table_check.llm.prices import Usage
from table_check.model import load_table, table_from_dict
from table_check.reading import transcribe as tx
from table_check.reading.context import write_context
from table_check.reading.cut import cut_paper
from table_check.reading.pages import CropsChanged, PageInput, TableInput, list_cut_tables
from table_check.reading.prompts import SYSTEM_IMAGE, SYSTEM_TEXT
from table_check.reading.reply import table_to_reply
from tests.reading.pdfmaker import corpus_with, sample_paper
from tests.reading.test_paper import needs_pdf
MODELS = ReaderModels("claude-haiku-5-5", "claude-haiku-5-5", "low", "disabled", 1000)
USAGE = Usage(1000, 1000, 0, 0)
NOTE = "Unstandardized coefficients. * p < .05"
def reply_for(paper_id, table_id, where="table"):
    t = table_from_dict({"paper_id": paper_id, "table_id": table_id, "kind": "regression",
                         "cells": [["Age", "Model 1", "coef", "0.183*"]]
                                  + [[f"Row {i}", "Model 1", "coef", f"{i}.50"] for i in range(20)],
                         "notes": {"quote": NOTE, "star_legend": {"*": 0.05}}, "sum_groups": []})
    d = table_to_reply(t)
    d["sources"][0]["where"] = where
    return Reply(json.dumps(d), "end_turn", USAGE, "claude-haiku-5-5"), t
def route(folder, pair, forwarded):
    (folder / "routes").mkdir(exist_ok=True)
    (folder / "routes" / f"{pair}.json").write_text(json.dumps({"pair_id": pair, "kind": "regression" if forwarded else "other",
                                                               "forwarded": forwarded, "attempts": 1}), encoding="utf-8")
@pytest.fixture
def tables(tmp_path, monkeypatch):
    corpus_with(tmp_path / "c", {"W1": sample_paper()})
    t = tmp_path / "t"
    cut_paper(tmp_path / "c", "W1", t)
    write_context(tmp_path / "c", "W1", t, 16000)
    route(t, "W1.T1", False); route(t, "W1.T2", True)            # W1.T3 has no route yet
    monkeypatch.setattr(tx, "prompt_bound", lambda system, texts, images: 1000)
    return t, tmp_path / "out"
def test_page_input_pair_id_is_its_table_id():
    from pathlib import Path
    assert PageInput("S000", "synthetic", Path("a.pdf"), Path("a.png")).pair_id == "S000"
@needs_pdf
def test_list_cut_tables(tables):
    t, _ = tables
    [item] = list_cut_tables(t)
    assert (item.pair_id, item.paper_id, item.table_id) == ("W1.T2", "W1", "T2")
    assert [p.name for p in item.pngs] == ["W1.T2.p1.png", "W1.T2.p2.png"]
    assert item.texts[1] == "Female            0.52\nMarried           0.31"
    assert item.context.startswith("Title: Paper W1\n\n") and not item.context.endswith("\n")
@needs_pdf
def test_a_crop_changed_after_cutting_is_refused(tables):
    t, _ = tables
    (t / "crops" / "W1.T2.p2.txt").write_text("Female 0.99\n", encoding="utf-8")
    with pytest.raises(CropsChanged, match="crops/W1.T2.p2.txt changed after it was cut"):
        list_cut_tables(t)
@needs_pdf
def test_transcribe_tables_happy(tables):
    t, out = tables
    ra, table = reply_for("W1", "T2", where="paper")
    rb, _ = reply_for("W1", "T2")
    fc = FakeClient([ra, rb])
    s = tx.transcribe_tables(t, out, fc, MODELS, Budget(10**9))
    assert (s.tables, s.calls, s.written, s.stopped) == (1, 2, {"a": 1, "b": 1}, None)
    assert load_table(out / "W1.T2.a.json") == table and load_table(out / "W1.T2.b.json") == table
    assert json.loads((out / "W1.T2.a.sources.json").read_text(encoding="utf-8")) == [
        {"field": "star_legend", "where": "paper", "words": NOTE}]
    a, b = fc.sent
    paper = TextBlock("<paper>\n" + (t / "context" / "W1.txt").read_text(encoding="utf-8").rstrip("\n") + "\n</paper>", cache=True)
    assert a.system == SYSTEM_IMAGE and b.system == SYSTEM_TEXT
    assert a.content[0] == paper and b.content[0] == paper
    assert [type(x).__name__ for x in a.content] == ["TextBlock", "TextBlock", "ImageBlock", "TextBlock", "ImageBlock"]
    assert a.content[1] == TextBlock("Image 1 of 2:") and a.content[3] == TextBlock("Image 2 of 2:")
    assert a.content[2] == ImageBlock((t / "crops" / "W1.T2.p1.png").read_bytes(), 429, 1174)
    assert b.content[1] == TextBlock("Part 1 of 2:\n<page>\n" + (t / "crops" / "W1.T2.p1.txt").read_text(encoding="utf-8").rstrip("\n")
                                     + "\n</page>\nPart 2 of 2:\n<page>\nFemale            0.52\nMarried           0.31\n</page>")
    rows = CallLedger.read_rows(out / "calls.sqlite")
    assert [(r["purpose"], r["pair_id"], r["reader"]) for r in rows] == [("transcribe", "W1.T2", "a"), ("transcribe", "W1.T2", "b")]
@needs_pdf
def test_without_a_context_file_no_paper_block(tables):
    t, out = tables
    (t / "context" / "W1.txt").unlink()
    ra, _ = reply_for("W1", "T2"); rb, _ = reply_for("W1", "T2")
    fc = FakeClient([ra, rb])
    tx.transcribe_tables(t, out, fc, MODELS, Budget(10**9))
    assert fc.sent[0].content[0] == TextBlock("Image 1 of 2:") and fc.sent[1].content[0].text.startswith("Part 1 of 2:")
@needs_pdf
def test_transcribe_tables_dry_run(tables):
    t, out = tables
    s = tx.transcribe_tables(t, out, None, MODELS, Budget(10**9), dry_run=True)
    assert (s.planned_calls, s.worst_case_nano, s.calls) == (2, 2 * 2 * 625_000, 0) and not out.exists()
def _proto_with(tmp_path, ids, status="APPROVED", withdrawn=()):
    import hashlib, shutil
    from pathlib import Path
    p = tmp_path / "proto"; p.mkdir()
    for name in ("protocol.toml", "journals.toml"):
        shutil.copy(Path("protocol") / name, p / name)
    text = (f'[calibration]\nstatus = "{status}"\nseed = "table-check-calibration-1"\n'
            + "".join(f'\n[[papers]]\npaper_id = "{i}"\ndoi = "10.9999/{i}"\npmcid = ""\nkey_source = "hand"\nwithdrawn = {"true" if i in withdrawn else "false"}\n' for i in ids))
    (p / "calibration.toml").write_text(text, encoding="utf-8", newline="\n")
    proto = (p / "protocol.toml").read_text(encoding="utf-8")
    old = proto.split("papers_sha256 = ")[1].split("\n")[0]
    new = '"' + hashlib.sha256(text.encode("utf-8")).hexdigest() + '"'
    (p / "protocol.toml").write_text(proto.replace(old, new), encoding="utf-8", newline="\n")
    return p / "protocol.toml"
@needs_pdf
def test_command_allows_calibration_tables_under_an_approved_list(tables, tmp_path, capsys, monkeypatch):
    from table_check.__main__ import main
    from table_check.corpus import calibration
    t, out = tables
    proto = _proto_with(tmp_path, ["W1"])
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)        # stands in for the repository's file
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--dry-run", "--protocol", str(proto),
                 "--record", str(tmp_path / "FROZEN.json")]) == 0
    text = capsys.readouterr().out
    assert "tables: 1" in text and "calls planned: 2" in text and str(tmp_path) not in text
    assert not (out / "calibration.json").exists()                          # a dry run writes nothing
    ra, _ = reply_for("W1", "T2"); rb, _ = reply_for("W1", "T2")
    monkeypatch.setattr("table_check.llm.client.make_client", lambda: FakeClient([ra, rb]))
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--protocol", str(proto),
                 "--record", str(tmp_path / "FROZEN.json")]) == 0
    pin = json.loads((out / "calibration.json").read_text(encoding="utf-8"))
    assert pin["paper_ids"] == ["W1"] and len(pin["calibration_sha256"]) == 64
@needs_pdf
def test_command_refuses_real_tables_not_on_the_list(tables, tmp_path, capsys, monkeypatch):
    from table_check.__main__ import main
    from table_check.corpus import calibration
    t, out = tables
    proto = _proto_with(tmp_path, ["W9"])
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--dry-run", "--protocol", str(proto),
                 "--record", str(tmp_path / "FROZEN.json")]) == 2
    assert "ProtocolNotFrozen" in capsys.readouterr().err
@needs_pdf
def test_a_list_in_another_protocol_file_is_not_honoured(tables, tmp_path, capsys):
    from table_check.__main__ import main
    t, out = tables
    proto = _proto_with(tmp_path, ["W1"])                                  # not the repository's protocol file
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--dry-run", "--protocol", str(proto),
                 "--record", str(tmp_path / "FROZEN.json")]) == 2
    assert "ProtocolNotFrozen" in capsys.readouterr().err
@needs_pdf
def test_a_reply_kept_from_an_earlier_run_writes_its_sources_on_resume(tables):
    t, out = tables
    ra, table = reply_for("W1", "T2", where="paper")
    rb, _ = reply_for("W1", "T2")
    tx.transcribe_tables(t, out, FakeClient([ra, rb]), MODELS, Budget(10**9))
    (out / "W1.T2.a.json").unlink(); (out / "W1.T2.a.sources.json").unlink()    # as if the run stopped there
    s = tx.transcribe_tables(t, out, FakeClient([]), MODELS, Budget(10**9))
    assert (s.calls, s.written, s.skipped_existing) == (0, {"a": 1, "b": 0}, 1)
    assert load_table(out / "W1.T2.a.json") == table
    assert json.loads((out / "W1.T2.a.sources.json").read_text(encoding="utf-8")) == [
        {"field": "star_legend", "where": "paper", "words": NOTE}]
@needs_pdf
def test_a_second_listing_cannot_add_a_paper_to_the_run(tables, tmp_path, monkeypatch):
    import dataclasses
    from table_check.__main__ import main
    from table_check.corpus import calibration
    t, out = tables
    proto = _proto_with(tmp_path, ["W1"])
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    real = tx.list_cut_tables
    def later(d, *a, **k):
        items = real(d, *a, **k)
        return items + [dataclasses.replace(items[0], pair_id="W9.T2", paper_id="W9")]
    monkeypatch.setattr(tx, "list_cut_tables", later)
    fc = FakeClient([reply_for("W1", "T2")[0], reply_for("W1", "T2")[0]])
    monkeypatch.setattr("table_check.llm.client.make_client", lambda: fc)
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--protocol", str(proto),
                 "--record", str(tmp_path / "FROZEN.json")]) == 0
    assert {r["pair_id"] for r in CallLedger.read_rows(out / "calls.sqlite")} == {"W1.T2"}
@needs_pdf
def test_an_item_outside_the_allowed_papers_is_refused_before_any_call(tables):
    t, out = tables
    fc = FakeClient([])
    with pytest.raises(ValueError, match="not on the calibration list"):
        tx.transcribe_tables(t, out, fc, MODELS, Budget(10**9), allowed_papers=frozenset({"W9"}))
    assert fc.sent == []
@needs_pdf
def test_tables_not_read_are_counted(tables):
    t, _ = tables
    items = list_cut_tables(t)
    assert (items.not_cut, items.routed_out, items.not_routed) == (0, 1, 1)
@needs_pdf
def test_the_command_prints_what_was_not_read(tables, tmp_path, capsys, monkeypatch):
    from table_check.__main__ import main
    import table_check.corpus.calibration as calibration
    t, out = tables
    proto = _proto_with(tmp_path, ["W1"])
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--dry-run",
                 "--protocol", str(proto), "--record", str(tmp_path / "F.json")]) == 0
    assert "not read: cut failed 0, routed out 1, not yet routed 1" in capsys.readouterr().out
@needs_pdf
def test_unsafe_ids_in_a_regions_file_are_refused(tables):
    t, _ = tables
    p = t / "regions" / "W1.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["tables"][1]["pair_id"] = "../x"
    p.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(ValueError, match="W1.json") as e:
        list_cut_tables(t)
    assert str(t) not in str(e.value)
@needs_pdf
def test_malformed_region_file_is_a_value_error_and_exit_2(tables, tmp_path, capsys):
    from table_check.__main__ import main
    t, out = tables
    (t / "regions" / "W1.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="W1.json"):
        list_cut_tables(t)
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--dry-run",
                 "--record", str(tmp_path / "F.json")]) == 2
@needs_pdf
def test_what_is_sent_is_what_was_checked(tables):
    t, out = tables
    [item] = list_cut_tables(t)
    (t / "crops" / "W1.T2.p1.png").write_bytes(b"changed")
    ra, _ = reply_for("W1", "T2"); rb, _ = reply_for("W1", "T2")
    fc = FakeClient([ra, rb])
    tx.transcribe_tables(t, out, fc, MODELS, Budget(10**9), items=[item])
    assert fc.sent[0].content[2].png != b"changed"
@needs_pdf
def test_a_context_longer_than_the_protocol_cap_is_refused(tables):
    t, _ = tables
    with pytest.raises(ValueError, match="W1.txt"):
        list_cut_tables(t, max_context=10)
@needs_pdf
def test_a_changed_list_under_a_second_run_exits_2(tables, tmp_path, capsys, monkeypatch):
    from table_check.__main__ import main
    from table_check.corpus import calibration
    t, out = tables
    proto = _proto_with(tmp_path, ["W1"])
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    out.mkdir()
    (out / "calibration.json").write_text(json.dumps({"calibration_sha256": "0" * 64, "paper_ids": ["W1"]}), encoding="utf-8")
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--protocol", str(proto),
                 "--record", str(tmp_path / "F.json")]) == 2
    assert "CalibrationChanged" in capsys.readouterr().err
@needs_pdf
def test_a_draft_run_with_an_unlisted_paper_is_refused_before_any_call(tables, tmp_path, capsys, monkeypatch):
    from table_check.__main__ import main
    from table_check.corpus import calibration
    t, out = tables
    route(t, "W1.T1", True)
    reg = json.loads((t / "regions" / "W1.json").read_text(encoding="utf-8"))
    proto = _proto_with(tmp_path, ["W1", "W2"])
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    # a second paper whose table is forwarded but which is not on the list
    import shutil
    shutil.copy(t / "regions" / "W1.json", t / "regions" / "W5.json")
    d = json.loads((t / "regions" / "W5.json").read_text(encoding="utf-8"))
    d["paper_id"] = "W5"
    for tb in d["tables"]:
        tb["pair_id"] = "W5." + tb["pair_id"].split(".")[1]
        for k in range(1, len(tb["parts"]) + 1):
            for ext in ("png", "txt"):
                shutil.copy(t / "crops" / f"W1.{tb['pair_id'].split('.')[1]}.p{k}.{ext}", t / "crops" / f"{tb['pair_id']}.p{k}.{ext}")
        route(t, tb["pair_id"], True)
    (t / "regions" / "W5.json").write_text(json.dumps(d), encoding="utf-8")
    fc = FakeClient([])
    monkeypatch.setattr("table_check.llm.client.make_client", lambda: fc)
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--protocol", str(proto),
                 "--record", str(tmp_path / "F.json")]) == 2
    assert fc.sent == [] and not out.exists()
@needs_pdf
def test_posted_protocol_with_calibration_papers_writes_the_pin(tables, tmp_path, monkeypatch):
    from datetime import date
    from table_check.__main__ import main
    from table_check.protocol import freeze_protocol, record_public_posting
    t, out = tables
    proto = _proto_with(tmp_path, ["W1"])
    rec = tmp_path / "FROZEN.json"
    from table_check.corpus import calibration
    monkeypatch.setattr(calibration, "REPOSITORY_PROTOCOL", proto)
    proto.write_text(proto.read_text(encoding="utf-8").replace("DRAFT", "FINAL"), encoding="utf-8", newline="\n")
    freeze_protocol(proto, rec, date(2026, 12, 14))
    record_public_posting(rec, "https://example.org/protocol", date(2026, 12, 14))
    ra, _ = reply_for("W1", "T2"); rb, _ = reply_for("W1", "T2")
    monkeypatch.setattr("table_check.llm.client.make_client", lambda: FakeClient([ra, rb]))
    assert main(["transcribe", str(t), str(out), "--tables", "--budget", "1", "--protocol", str(proto),
                 "--record", str(rec)]) == 0
    assert json.loads((out / "calibration.json").read_text(encoding="utf-8"))["paper_ids"] == ["W1"]


def _count_reply(m):
    t = table_from_dict({"paper_id": "W1", "table_id": "T2", "kind": "regression",
                         "cells": [[f"R{i}", "Model 1", "coef", f"{i}.5"] for i in range(m)],
                         "notes": {}, "sum_groups": []})
    return json.dumps(table_to_reply(t))


def _count_input(t_numbers):
    texts = (" ".join(f"{i}.25" for i in range(t_numbers)),)
    return TableInput("W1.T2", "W1", "T2", (), texts, None)


def test_a_short_reply_is_refused_with_the_counts_only():
    table, reason, sources = tx._validate("end_turn", _count_reply(4), _count_input(156))
    assert (table, reason, sources) == (None, "lists 4 numbers; the table's text holds about 156", ())


@pytest.mark.parametrize("m, t", [(10, 25), (106, 231), (3, 29), (10, 30), (11, 31)])
def test_a_reply_that_is_long_enough_or_a_text_that_is_short_is_kept(m, t):
    table, reason, _ = tx._validate("end_turn", _count_reply(m), _count_input(t))
    assert reason is None and table is not None


@pytest.mark.parametrize("m, t", [(10, 31), (70, 213)])
def test_more_replies_refused_by_the_count(m, t):
    table, reason, _ = tx._validate("end_turn", _count_reply(m), _count_input(t))
    assert table is None and reason == f"lists {m} numbers; the table's text holds about {t}"


def test_numbers_are_counted_as_runs_with_one_separator():
    page = TableInput("W1.T2", "W1", "T2", (), ("1,234.5 and 0.5 x 12 3", "7"), None)
    assert tx._text_numbers(page) == 5


def test_a_whole_page_reading_is_never_counted():
    page = PageInput("T2", "W1", None, None)
    table, reason, _ = tx._validate("end_turn", _count_reply(1), page)
    assert reason is None and table is not None


@needs_pdf
def test_a_refused_short_reply_is_retried_with_the_same_request_then_unreadable(tables, monkeypatch):
    import dataclasses
    t, out = tables
    real = tx.list_cut_tables
    def many(d, *a, **k):
        items = real(d, *a, **k)
        return [dataclasses.replace(i, texts=(" ".join(f"{n}.5" for n in range(156)),)) for i in items]
    monkeypatch.setattr(tx, "list_cut_tables", many)
    short = Reply(_count_reply(4), "end_turn", USAGE, "claude-haiku-5-5")
    fc = FakeClient([short, short, short, short])
    s = tx.transcribe_tables(t, out, fc, MODELS, Budget(10**9))
    assert s.calls == 4 and s.written == {"a": 0, "b": 0}
    a1, a2, b1, b2 = fc.sent
    assert a1 == a2 and b1 == b2
    assert [r["outcome"] for r in CallLedger.read_rows(out / "calls.sqlite")] == ["invalid"] * 4
    d = json.loads((out / "W1.T2.a.unreadable.json").read_text(encoding="utf-8"))
    assert "lists 4 numbers; the table's text holds about 156" in json.dumps(d)
