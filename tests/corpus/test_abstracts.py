# tests/corpus/test_abstracts.py
import datetime as dt, hashlib, json
import pytest
from table_check.corpus.fetch import FakeFetcher
from table_check.corpus.harvest import harvest
from table_check.corpus.openalex import InvalidWork, candidate_from_dict, candidate_to_dict, parse_work, read_abstract
from table_check.corpus.sample import read_candidates
from tests.corpus.fixtures import scripted_harvest, work, write_protocol
NOW = lambda: dt.datetime(2026, 12, 14, 6, 0, tzinfo=dt.timezone.utc)
INDEX = {"Arrests": [0], "fell": [1], "in": [2, 5], "Ohio": [3], "and": [4], "Texas.": [6]}
def test_the_abstract_is_rebuilt_from_its_index():
    assert read_abstract({"abstract_inverted_index": INDEX}) == ("Arrests fell in Ohio and in Texas.", "present")
    assert read_abstract({"abstract_inverted_index": {"b": [3], "a": [0]}}) == ("a b", "present")   # a gap is skipped
    assert read_abstract({"abstract_inverted_index": {" ": [0]}}) == (None, "absent")
@pytest.mark.parametrize("obj", [{}, {"abstract_inverted_index": None}, {"abstract_inverted_index": {}}])
def test_no_abstract(obj):
    assert read_abstract(obj) == (None, "absent")
@pytest.mark.parametrize("index", [[], "text", {"a": [0], "b": [0]}, {"a": [-1]}, {"a": [True]}, {"a": ["0"]},
                                   {"a": []}, {"a": [10_000]}, {"a": 0}, {1: [0]}])
def test_an_index_that_cannot_be_read(index):
    assert read_abstract({"abstract_inverted_index": index}) == (None, "unreadable")
def test_a_work_keeps_its_abstract_and_a_bad_index_does_not_refuse_it():
    w = work(1); w["abstract_inverted_index"] = INDEX
    assert parse_work(w, "S10").abstract == "Arrests fell in Ohio and in Texas."
    w["abstract_inverted_index"] = {"a": [0], "b": [0]}
    assert parse_work(w, "S10").abstract is None
def test_a_candidate_written_before_abstracts_were_kept_still_loads():
    w = work(1); w["abstract_inverted_index"] = INDEX
    d = candidate_to_dict(parse_work(w, "S10"))
    assert d["abstract"] == "Arrests fell in Ohio and in Texas."
    old = {k: v for k, v in d.items() if k != "abstract"}
    assert candidate_from_dict(old).abstract is None
    with pytest.raises(InvalidWork):
        candidate_from_dict({**d, "abstract": 7})
def test_the_harvest_keeps_and_counts_abstracts(tmp_path):
    proto = write_protocol(tmp_path / "p"); out = tmp_path / "out"
    works = [work(i) for i in range(1, 5)]
    works[0]["abstract_inverted_index"] = INDEX
    works[1]["abstract_inverted_index"] = None
    works[2]["abstract_inverted_index"] = {"a": [0], "b": [0]}
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": works})), now=NOW)
    h = json.loads((out / "harvest.json").read_text(encoding="utf-8"))
    assert h["abstracts"] == {"present": 1, "absent": 2, "unreadable": 1}
    candidates, _ = read_candidates(out)
    assert [c.abstract for c in candidates] == ["Arrests fell in Ohio and in Texas.", None, None, None]
def test_an_old_harvest_folder_still_reads(tmp_path):
    proto = write_protocol(tmp_path / "p"); out = tmp_path / "out"
    harvest(proto, out, FakeFetcher(scripted_harvest(proto, {"S10": [work(1), work(2)]})), now=NOW)
    lines = [json.loads(l) for l in (out / "candidates.jsonl").read_text(encoding="utf-8").splitlines()]
    old = "".join(json.dumps({k: v for k, v in d.items() if k != "abstract"}) + "\n" for d in lines).encode("utf-8")
    (out / "candidates.jsonl").write_bytes(old)
    h = json.loads((out / "harvest.json").read_text(encoding="utf-8"))
    h["candidates_sha256"] = hashlib.sha256(old).hexdigest(); del h["abstracts"]
    (out / "harvest.json").write_text(json.dumps(h), encoding="utf-8")
    candidates, _ = read_candidates(out)
    assert [(c.paper_id, c.abstract) for c in candidates] == [("W1", None), ("W2", None)]
