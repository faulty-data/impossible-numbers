# tests/corpus/test_sample.py
import datetime as dt, hashlib, json
import pytest
from table_check.corpus.fetch import FakeFetcher
from table_check.corpus.harvest import harvest
from table_check.corpus.openalex import parse_work
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.sample import (CorpusChanged, JournalsNotApproved, SampleExists, SampleSummary, draw_sample,
                                       rank_key, sample_order)
from table_check.protocol import ProtocolNotFrozen, freeze_protocol
from tests.corpus.fixtures import scripted_harvest, work, write_protocol
NOW = lambda: dt.datetime(2026, 12, 14, 7, 0, tzinfo=dt.timezone.utc)
def cand(n, **kw): return parse_work(work(n, **kw), "S10")
def test_rank_key():
    assert rank_key("s1", "W1") == hashlib.sha256(b"s1:W1").hexdigest() == (
        "54848083473cbacd123b9dfc0694851fe772ff129c0c59c90da9fe8388f905c9")
def test_sample_order(tmp_path):
    rules = load_corpus_rules(write_protocol(tmp_path, licences=("cc-by",)))
    cands = [cand(1), cand(2), cand(3), cand(4), cand(5, retracted=True), cand(6, licence="cc-by-nc"),
             cand(7, version="acceptedVersion"), cand(8, pdf=False), cand(10, date="1999-12-31"), cand(11, paratext=True)]
    order, ineligible = sample_order(cands, rules)
    assert order == ["W4", "W1", "W2", "W3"]
    assert ineligible == {"retracted": 1, "paratext": 1, "licence": 1, "version": 1, "no_pdf_url": 1, "date": 1}
def test_order_kept_when_candidates_are_added(tmp_path):
    rules = load_corpus_rules(write_protocol(tmp_path))
    order, _ = sample_order([cand(9), cand(3), cand(2), cand(1), cand(4)], rules)
    assert order == ["W9", "W4", "W1", "W2", "W3"]
def harvested(tmp_path, approved=True):
    proto = write_protocol(tmp_path / "p", approved=approved); out = tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": [work(i) for i in range(1, 7)]})), now=NOW)
    return proto, tmp_path / "p" / "FROZEN.json", out
def test_draw_needs_a_frozen_protocol_and_an_approved_list(tmp_path):
    proto, rec, out = harvested(tmp_path, approved=False)
    with pytest.raises(ProtocolNotFrozen):
        draw_sample(out, proto, rec, now=NOW)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    with pytest.raises(JournalsNotApproved):
        draw_sample(out, proto, rec, now=NOW)
    assert not (out / "sample.json").exists()
def test_draw_writes_the_sample(tmp_path):
    proto, rec, out = harvested(tmp_path)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    assert draw_sample(out, proto, rec, now=NOW) == SampleSummary(candidates=6, eligible=6, ineligible={}, sample_size=3)
    d = json.loads((out / "sample.json").read_text(encoding="utf-8"))
    ids = [f"W{i}" for i in range(1, 7)]
    assert d["order"] == sorted(ids, key=lambda p: (rank_key("s1", p), p))
    assert (d["seed"], d["sample_size"], d["eligible"], d["ineligible"]) == ("s1", 3, 6, {})
    assert d["protocol_sha256"] == hashlib.sha256(proto.read_bytes()).hexdigest() and d["drawn_utc"] == "2026-12-14T07:00:00Z"
    h = json.loads((out / "harvest.json").read_text(encoding="utf-8"))
    assert d["candidates_sha256"] == h["candidates_sha256"]
    with pytest.raises(SampleExists):
        draw_sample(out, proto, rec, now=NOW)
def test_candidates_edited_after_the_harvest(tmp_path):
    proto, rec, out = harvested(tmp_path)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    with open(out / "candidates.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write("\n")
    with pytest.raises(CorpusChanged, match="candidates.jsonl changed"):
        draw_sample(out, proto, rec, now=NOW)
# --- final review: the harvest must have been made under the protocol's frame, and each file is named
from table_check.corpus.sample import read_candidates
def _edit_json(path, change):
    d = json.loads(path.read_text(encoding="utf-8")); change(d)
    path.write_text(json.dumps(d), encoding="utf-8")
@pytest.mark.parametrize("change", [lambda d: d.update(from_date="1990-01-01"), lambda d: d.update(work_type="review"),
                                    lambda d: d.update(filter_licences=["cc-by"]), lambda d: d.pop("from_date")])
def test_a_harvest_under_other_corpus_rules_is_refused(tmp_path, change):
    proto, rec, out = harvested(tmp_path)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    _edit_json(out / "harvest.json", change)
    with pytest.raises(CorpusChanged, match="the harvest was made under other corpus rules"):
        draw_sample(out, proto, rec, now=NOW)
    assert not (out / "sample.json").exists()
def test_a_protocol_date_changed_after_the_harvest_is_refused(tmp_path):
    proto, rec, out = harvested(tmp_path)
    proto.write_text(proto.read_text(encoding="utf-8").replace('from_date = "2000-01-01"', 'from_date = "1990-01-01"'),
                     encoding="utf-8", newline="\n")
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    with pytest.raises(CorpusChanged, match="other corpus rules"):
        draw_sample(out, proto, rec, now=NOW)
def test_a_harvest_with_another_journal_list_is_refused(tmp_path):
    proto, rec, out = harvested(tmp_path)
    freeze_protocol(proto, rec, dt.date(2026, 12, 14))
    _edit_json(out / "harvest.json", lambda d: d.update(journals_sha256="0" * 64))
    with pytest.raises(CorpusChanged, match="another journal list"):
        draw_sample(out, proto, rec, now=NOW)
def test_read_candidates_names_the_file(tmp_path):
    proto, rec, out = harvested(tmp_path)
    h = out / "harvest.json"; good = h.read_bytes()
    h.write_text("{not json", encoding="utf-8")
    with pytest.raises(CorpusChanged, match="^harvest.json cannot be read$"):
        read_candidates(out)
    for bad in ([], {"candidates": 6}, {"candidates_sha256": 5}, {"candidates_sha256": None}):
        h.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(CorpusChanged, match="^harvest.json is not a harvest record$"):
            read_candidates(out)
    h.write_bytes(good)
    c = out / "candidates.jsonl"; cand = c.read_bytes()
    c.unlink()
    with pytest.raises(CorpusChanged, match="^candidates.jsonl cannot be read$"):
        read_candidates(out)
    c.write_bytes(b"not json\n")
    _edit_json(h, lambda d: d.update(candidates_sha256=hashlib.sha256(b"not json\n").hexdigest()))
    with pytest.raises(CorpusChanged, match="^candidates.jsonl cannot be read$"):
        read_candidates(out)
    c.write_bytes(cand + b"\n")
    with pytest.raises(CorpusChanged, match="^candidates.jsonl changed after the harvest$"):
        read_candidates(out)
