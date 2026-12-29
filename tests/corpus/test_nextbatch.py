# tests/corpus/test_nextbatch.py: further batches after the pilot, on a made-up order with known outcomes (no network)
import datetime as dt, hashlib, json
from types import SimpleNamespace
import pytest
from table_check.corpus import run
from table_check.corpus.fetch import FakeFetcher, FetchResult
from table_check.corpus.nextbatch import draw_batch
from table_check.corpus.run import check_drawn_sample, load_record, SampleMismatch, verify_corpus
from table_check.corpus.sample import CorpusChanged
from table_check.protocol import ProtocolNotPosted, freeze_protocol, record_public_posting
from tests.corpus.fixtures import write_protocol
from tests.corpus.test_hand_download import NOW, build, fetcher, go, good, refuse, store_marker

# rank:  1-12 e (the pilot's scripted papers)   13 e  14 e(404)  15 h(slot)  16 e  17 e(404)  18 e(other licence)
#        19-22 r (19-21 refuse, 22 not asked)   23-28 e(404)  29 e  30 h(slot)  31 e  32 h  33 e
#        34-37 r (34-36 refuse, 37 not asked)   38-44 e
PATTERN = "e" * 12 + "eeheee" + "rrrr" + "e" * 7 + "hehe" + "rrrr" + "e" * 7
NOT_FOUND = FetchResult(404, None, b"", "x.org")


def amended(tmp_path, b, name="c", amends=None, post=True, hand_papers=2, with_hand=True):
    """The protocol of the batches: the pilot's rules, naming the pilot's protocol as one it amends."""
    sha = hashlib.sha256(b.proto.read_bytes()).hexdigest()
    p = write_protocol(tmp_path / name, approved=True, sample_size=14)
    if with_hand:
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(f'\n[hand]\nhosts = ["h.org"]\npapers = {hand_papers}\n')
    text = p.read_text(encoding="utf-8").replace('status = "final"\n', f'status = "final"\namends = {json.dumps(amends if amends is not None else [sha])}\n')
    p.write_text(text, encoding="utf-8", newline="\n")
    rec = tmp_path / name / "FROZEN.json"
    freeze_protocol(p, rec, dt.date(2026, 12, 18))
    if post:
        record_public_posting(rec, "https://example.org/protocol", dt.date(2026, 12, 18))
    return p, rec


@pytest.fixture
def world(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, PATTERN, hand_papers=2, size=14)
    go(b, fetcher(b))                                               # the pilot: scripted ranks 1-12, slots 15 and 30
    assert [r["rank"] for r in load_record(b.out)] == [*range(1, 13), 15, 30]
    b.texts[b.order[17]] = "Licensed under CC BY-NC-ND 4.0."        # rank 18 names another licence
    b.cproto, b.crec = amended(tmp_path, b)
    b.tmp = tmp_path
    return b


def fake(b, extra=None):
    answers = {13: NOT_FOUND, 16: NOT_FOUND, 18: refuse(), 19: refuse(), 20: refuse(),
               33: refuse(), 34: refuse(), 35: refuse()}
    answers.update({i: NOT_FOUND for i in range(22, 28)})
    answers.update(extra or {})
    return fetcher(b, answers)


def batch(b, name, after, size=5, limit=100, fk=None):
    fk = fk or fake(b)
    s = draw_batch(b.out, b.tmp / name, [*after], size, b.cproto, b.crec, fk, limit, now=NOW)
    return s, fk


def registry(b):
    f = b.out / "batches-drawn.jsonl"
    return [json.loads(l) for l in f.read_text(encoding="utf-8").split("\n") if l] if f.exists() else []


def unregister(b, name):
    """Take a folder out of the registry, as if it had never been drawn (to compare two draws from one chain)."""
    f = b.out / "batches-drawn.jsonl"
    keep = [e for e in registry(b) if e["folder"] != name]
    f.write_text("".join(json.dumps(e) + "\n" for e in keep), encoding="utf-8")


def ranks(d): return [r["rank"] for r in load_record(d)]
def cj(d): return json.loads((d / "corpus.json").read_text(encoding="utf-8"))
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_first_batch_starts_after_the_last_scripted_paper_and_skips_the_hand_slots(world):
    b = world
    s, fk = batch(b, "b1", [b.out])
    d = b.tmp / "b1"
    rows = load_record(d)
    asked = [13, 14, 16, 17, 18, 19, 20, 21, 23, 24, 25, 26, 27, 28, 29, 31, 33]
    assert ranks(d) == sorted(asked + [22, 32])                             # 15 and 30 are not tried again
    by_rank = {r["rank"]: r for r in rows}
    assert [by_rank[i]["outcome"] for i in (13, 14, 18, 19, 22, 23, 32, 33)] == [
        "ok", "http_404", "ok", "http_403", "host_refused", "http_404", "hand_host", "ok"]
    assert [i for i, r in by_rank.items() if r["accepted"]] == [13, 16, 29, 31, 33]
    assert by_rank[18]["licence_finding"] == "pdf_differs" and by_rank[32]["licence_finding"] is None
    assert fk.requested == [b.urls[b.order[i - 1]] for i in asked]          # nothing for ranks 22 and 32
    assert (s.accepted, s.considered, s.requests, s.stopped, s.first_rank, s.last_rank) == (5, 19, 17, None, 13, 33)
    c = cj(d)
    assert c["first_rank"] == 13 and c["last_rank"] == 33 and c["batch_size"] == 5 and c["stopped"] is None
    assert c["after"] == [sha(b.out / "corpus.json")] and c["accepted"] == 5 and c["considered"] == 19
    assert c["passed_over_by_host"] == {"hand_host": {"h.org": 1}, "host_refused": {"r.org": 1}}
    assert c["host_refused"] == {"r.org": 1}
    assert c["papers_sha256"] == sha(d / "papers.jsonl") and c["sample_sha256"] == sha(b.out / "sample.json")


def test_a_batch_folder_reads_like_a_corpus_folder(world):
    b = world
    batch(b, "b1", [b.out])
    problems, papers, _ = verify_corpus(b.tmp / "b1")
    assert problems == [] and papers == 19
    from table_check.reading.paper import open_paper
    data, row = open_paper(b.tmp / "b1", b.order[12])                      # what cut-tables reads
    assert data.startswith(b"%PDF-") and row["accepted"] is True


def test_the_second_batch_starts_after_the_first_and_repeats_nothing(world):
    b = world
    batch(b, "b1", [b.out])
    s, fk = batch(b, "b2", [b.out, b.tmp / "b1"])
    d = b.tmp / "b2"
    assert ranks(d) == [*range(34, 43)]
    assert [r["outcome"] for r in load_record(d)][:4] == ["http_403", "http_403", "http_403", "host_refused"]
    assert (s.accepted, s.requests, s.first_rank, s.last_rank) == (5, 8, 34, 42)
    assert fk.requested == [b.urls[b.order[i - 1]] for i in (34, 35, 36, 38, 39, 40, 41, 42)]
    c = cj(d)
    assert c["passed_over_by_host"] == {"hand_host": {}, "host_refused": {"r.org": 1}}
    assert c["after"] == [sha(b.out / "corpus.json"), sha(b.tmp / "b1" / "corpus.json")]
    seen = [r["paper_id"] for folder in (b.out, b.tmp / "b1", d) for r in load_record(folder)]
    assert len(seen) == len(set(seen))


def test_a_hand_accepted_slot_does_not_move_the_start(tmp_path, monkeypatch):
    b = build(tmp_path, monkeypatch, PATTERN, hand_papers=2, size=14)
    store_marker(b, 14)                                                    # the paper at rank 15 was filed by hand
    go(b, fetcher(b))
    assert [r["outcome"] for r in load_record(b.out)][-2:] == ["ok", "hand_pending"]
    b.cproto, b.crec, b.tmp = (*amended(tmp_path, b), tmp_path)
    batch(b, "b1", [b.out])
    assert ranks(tmp_path / "b1")[0] == 13


def test_a_stop_and_a_second_run_give_the_same_record_as_one_run(world):
    b = world
    batch(b, "b1", [b.out])
    batch(b, "whole", [b.out, b.tmp / "b1"])
    unregister(b, "whole")
    s1, _ = batch(b, "part", [b.out, b.tmp / "b1"], limit=2)               # stops among the refusals
    assert s1.stopped == "limit" and s1.requests == 2 and cj(b.tmp / "part")["stopped"] == "limit"
    s2, fk = batch(b, "part", [b.out, b.tmp / "b1"], limit=100)
    assert s2.stopped is None and fk.requested[0] == b.urls[b.order[35]]   # it carries on at rank 36, asking nothing twice
    assert (b.tmp / "part" / "papers.jsonl").read_bytes() == (b.tmp / "whole" / "papers.jsonl").read_bytes()
    assert cj(b.tmp / "part") == cj(b.tmp / "whole")


def test_a_run_started_again_after_it_finished_asks_for_nothing(world):
    b = world
    batch(b, "b1", [b.out])
    before = (b.tmp / "b1" / "papers.jsonl").read_bytes()
    s, fk = batch(b, "b1", [b.out])
    assert fk.requested == [] and s.requests == 0 and (b.tmp / "b1" / "papers.jsonl").read_bytes() == before


def test_the_walk_can_run_out(world):
    b = world
    s, _ = batch(b, "big", [b.out], size=100)
    assert s.stopped == "exhausted" and ranks(b.tmp / "big")[-1] == 44 and cj(b.tmp / "big")["stopped"] == "exhausted"


def test_an_after_folder_that_does_not_match_its_checksum_is_refused(world):
    b = world
    with open(b.out / "papers.jsonl", "ab") as f:
        f.write(b"\n")
    fk = fake(b)
    with pytest.raises(CorpusChanged) as e:
        batch(b, "b1", [b.out], fk=fk)
    assert "papers.jsonl" in str(e.value) and str(b.out) not in str(e.value)
    assert fk.requested == [] and not (b.tmp / "b1").exists()


def test_a_missing_after_folder_is_refused(world):
    b = world
    with pytest.raises(FileNotFoundError):
        batch(b, "b1", [b.out, b.tmp / "nowhere"])
    assert not (b.tmp / "b1").exists()


def test_an_after_folder_of_another_sample_is_refused(world):
    b = world
    batch(b, "b1", [b.out])
    c = cj(b.tmp / "b1"); c["sample_sha256"] = "0" * 64
    (b.tmp / "b1" / "corpus.json").write_text(json.dumps(c), encoding="utf-8")
    with pytest.raises(CorpusChanged):
        batch(b, "b2", [b.out, b.tmp / "b1"])


def test_no_after_folder_is_refused(world):
    with pytest.raises(ValueError):
        batch(world, "b1", [])


# ---- the protocol version of the sample ----

def test_a_sample_drawn_under_a_named_version_is_accepted(world):
    b = world
    assert check_drawn_sample(b.out, b.cproto, b.crec).size == 14


def test_a_sample_drawn_under_any_other_version_is_refused(world):
    b = world
    p, rec = amended(b.tmp, b, name="d", amends=["0" * 64])
    with pytest.raises(SampleMismatch):
        check_drawn_sample(b.out, p, rec)
    p, rec = amended(b.tmp, b, name="e", amends=[])
    with pytest.raises(SampleMismatch):
        check_drawn_sample(b.out, p, rec)


def test_a_changed_order_is_still_refused_under_an_amended_protocol(world):
    b = world
    d = json.loads((b.out / "sample.json").read_text(encoding="utf-8"))
    d["order"][0], d["order"][1] = d["order"][1], d["order"][0]
    (b.out / "sample.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(CorpusChanged):
        check_drawn_sample(b.out, b.cproto, b.crec)


@pytest.mark.parametrize("bad", ['"abc"', '["XYZ"]', '[1]', '["' + "a" * 63 + '"]', '["' + "a" * 64 + '", "' + "a" * 64 + '"]'])
def test_amends_must_be_a_list_of_distinct_checksums(world, bad):
    b = world
    p, rec = amended(b.tmp, b, name="f")
    p2 = b.tmp / "g"; p2.mkdir()
    import re
    text = re.sub(r"amends = \[.*\]", "amends = " + bad, p.read_text(encoding="utf-8"))
    (p2 / "journals.toml").write_bytes((p.parent / "journals.toml").read_bytes())
    (p2 / "protocol.toml").write_text(text, encoding="utf-8", newline="\n")
    from table_check.protocol import load_amends
    with pytest.raises(ValueError):
        load_amends(p2 / "protocol.toml")


def test_no_amends_is_an_empty_list(world):
    from table_check.protocol import load_amends
    assert load_amends(world.proto) == () and len(load_amends(world.cproto)) == 1


# ---- the command ----

def use(monkeypatch, fk):
    monkeypatch.setattr("table_check.corpus.fetch.make_fetcher", lambda: fk)


def args(b, name, *after, extra=()):
    out = ["corpus-batch", str(b.out), str(b.tmp / name), "--max-downloads", "50",
           "--protocol", str(b.cproto), "--record", str(b.crec), *extra]
    for a in after:
        out += ["--after", str(a)]
    return out


def test_the_command(world, monkeypatch, capsys):
    from table_check.__main__ import main
    b = world
    use(monkeypatch, fake(b))
    assert main(args(b, "b1", b.out)) == 6                                # the protocol's size is 14: the order runs out first
    text = capsys.readouterr().out
    assert "accepted: 12 of 14" in text and "first rank: 13" in text and "last rank: 44" in text and "stopped: exhausted" in text
    assert "passed over (hand_host) h.org: 1" in text and "passed over (host_refused) r.org: 5" in text and str(b.tmp) not in text
    with pytest.raises(SystemExit):
        main(args(b, "b1", b.out, extra=["--size", "5"]))                 # the size is not an option


def test_the_command_needs_the_posted_protocol_and_an_after_folder(world, monkeypatch, capsys):
    from table_check.__main__ import main
    b = world
    b.cproto, b.crec = amended(b.tmp, b, name="h", post=False)
    use(monkeypatch, fake(b))
    assert main(args(b, "b1", b.out)) == 2 and "ProtocolNotPosted" in capsys.readouterr().err
    assert not (b.tmp / "b1").exists()
    b.cproto, b.crec = amended(b.tmp, b, name="i")
    assert main(args(b, "b1")) == 2
    assert main(args(b, "b1", b.tmp / "nowhere")) == 2 and "FileNotFoundError" in capsys.readouterr().err


# ---- fix round 1 ----

def test_a_protocol_without_hand_rules_is_refused(world):
    b = world
    b.cproto, b.crec = amended(b.tmp, b, name="nh", with_hand=False)
    fk = fake(b)
    with pytest.raises(ValueError) as e:
        batch(b, "b1", [b.out], fk=fk)
    assert "[hand]" in str(e.value) and fk.requested == [] and not (b.tmp / "b1").exists()


def test_the_earlier_folders_must_be_the_whole_chain_in_order(world):
    b = world
    batch(b, "b1", [b.out])
    batch(b, "b2", [b.out, b.tmp / "b1"])
    for name, chain in (("x1", [b.out, b.tmp / "b2"]),                      # b1 left out
                        ("x2", [b.tmp / "b1", b.out]),                      # out of order
                        ("x3", [b.tmp / "b1"]),                             # the pilot is missing
                        ("x4", [b.out, b.tmp / "b2", b.tmp / "b1"])):
        fk = fake(b)
        with pytest.raises(CorpusChanged) as e:
            batch(b, name, chain, fk=fk)
        assert "chain" in str(e.value) and fk.requested == [] and not (b.tmp / name).exists()
    s, _ = batch(b, "x5", [b.out, b.tmp / "b1", b.tmp / "b2"])      # the whole chain is accepted
    assert s.first_rank == 43


def test_an_earlier_batch_left_unfilled_is_refused(world):
    b = world
    batch(b, "part", [b.out], limit=2)
    assert cj(b.tmp / "part")["stopped"] == "limit"
    with pytest.raises(CorpusChanged) as e:
        batch(b, "next", [b.out, b.tmp / "part"])
    assert "unfilled" in str(e.value)
    unregister(b, "part")
    batch(b, "big", [b.out], size=100)
    assert cj(b.tmp / "big")["stopped"] == "exhausted"
    with pytest.raises(CorpusChanged):
        batch(b, "next", [b.out, b.tmp / "big"])


def test_the_batch_folder_may_not_be_a_folder_already_read(world, monkeypatch):
    from table_check import batch as locks
    b = world
    batch(b, "b1", [b.out])
    monkeypatch.setattr(locks, "_take_lock", lambda d: pytest.fail("a lock was taken"))
    before = {p: p.stat().st_mtime_ns for d in (b.out, b.tmp / "b1") for p in d.rglob("*") if p.is_file()}
    for target in (b.out, b.tmp / "b1", b.out / ".." / b.out.name, b.out / "inside"):
        fk = fake(b)
        with pytest.raises(ValueError) as e:
            draw_batch(b.out, target, [b.out, b.tmp / "b1"], 5, b.cproto, b.crec, fk, 100, now=NOW)
        assert "batch folder" in str(e.value) and fk.requested == []
    assert before == {p: p.stat().st_mtime_ns for d in (b.out, b.tmp / "b1") for p in d.rglob("*") if p.is_file()}


def test_malformed_amends_has_its_own_error(world):
    import re
    b = world
    p, rec = amended(b.tmp, b, name="m")
    text = re.sub(r"amends = \[.*\]", 'amends = ["xyz"]', p.read_text(encoding="utf-8"))
    p.parent.joinpath("protocol.toml").write_text(text, encoding="utf-8", newline="\n")
    rec2 = b.tmp / "m" / "FROZEN2.json"
    freeze_protocol(p, rec2, dt.date(2026, 12, 18))
    with pytest.raises(ValueError) as e:
        check_drawn_sample(b.out, p, rec2)
    assert "amends" in str(e.value) and not isinstance(e.value, CorpusChanged)


def test_other_hand_rules_than_the_pilots_are_refused(world):
    b = world
    for name, papers in (("h3", 3),):
        b.cproto, b.crec = amended(b.tmp, b, name=name, hand_papers=papers)
        fk = fake(b)
        with pytest.raises(CorpusChanged) as e:
            batch(b, "b1", [b.out], fk=fk)
        assert "hand" in str(e.value) and fk.requested == [] and not (b.tmp / "b1").exists()
    c = cj(b.out); c["hand"]["hosts"] = ["other.org"]
    (b.out / "corpus.json").write_text(json.dumps(c), encoding="utf-8")
    b.cproto, b.crec = amended(b.tmp, b, name="h2")
    with pytest.raises(CorpusChanged):
        batch(b, "b1", [b.out])


def test_a_paper_with_no_host_is_counted_under_its_own_key(world, monkeypatch):
    from table_check.corpus import nextbatch
    b = world
    real = nextbatch.host_of
    monkeypatch.setattr(nextbatch, "host_of", lambda u: None if u and "h.org" in u else real(u))
    batch(b, "b1", [b.out])
    assert cj(b.tmp / "b1")["passed_over_by_host"]["hand_host"] == {"(no host)": 1}


# ---- final review fixes ----

def test_the_registry_has_one_line_per_batch_and_is_written_before_any_request(world, monkeypatch):
    from table_check.corpus import nextbatch
    b = world
    pilot_files = {p.name for p in b.out.iterdir()}
    pilot_corpus = (b.out / "corpus.json").read_bytes()
    seen = []
    real = nextbatch.download_one
    monkeypatch.setattr(nextbatch, "download_one", lambda *a, **k: (seen.append(registry(b)), real(*a, **k))[1])
    batch(b, "b1", [b.out])
    assert seen and seen[0][0]["folder"] == "b1" and seen[0][0]["index"] == 1
    batch(b, "b2", [b.out, b.tmp / "b1"])
    reg = registry(b)
    assert [(e["folder"], e["index"]) for e in reg] == [("b1", 1), ("b2", 2)]
    assert all(e["at"].endswith("Z") and set(e) == {"folder", "index", "at", "path"} for e in reg)
    assert [e["path"] for e in reg] == [str((b.tmp / "b1").resolve()), str((b.tmp / "b2").resolve())]
    assert {p.name for p in b.out.iterdir()} == pilot_files | {"batches-drawn.jsonl", "batches-drawn.lock"}
    assert (b.out / "corpus.json").read_bytes() == pilot_corpus


def test_a_batch_needs_the_pilot_and_every_registered_batch_in_order(world):
    b = world
    batch(b, "b1", [b.out])
    batch(b, "b2", [b.out, b.tmp / "b1"])
    for name, chain in (("y1", [b.out]), ("y2", [b.out, b.tmp / "b1"])):  # a registered batch left out
        fk = fake(b)
        with pytest.raises(CorpusChanged) as e:
            batch(b, name, chain, fk=fk)
        assert "registry" in str(e.value) and fk.requested == [] and not (b.tmp / name).exists()
    assert [e["folder"] for e in registry(b)] == ["b1", "b2"]


def test_two_new_folders_from_the_same_chain_are_refused(world):
    b = world
    batch(b, "b1", [b.out])
    fk = fake(b)
    with pytest.raises(CorpusChanged) as e:
        batch(b, "dup", [b.out], fk=fk)
    assert "registry" in str(e.value) and fk.requested == [] and not (b.tmp / "dup").exists()
    assert [e["folder"] for e in registry(b)] == ["b1"]


def test_a_registered_folder_may_be_resumed_only_on_the_chain_before_it(world):
    b = world
    batch(b, "b1", [b.out], limit=2)
    batch(b, "b1", [b.out])                                                # resumed: allowed
    batch(b, "b2", [b.out, b.tmp / "b1"])
    s, fk = batch(b, "b1", [b.out])                                        # an old folder again, after b2 exists
    assert fk.requested == [] and [e["folder"] for e in registry(b)] == ["b1", "b2"]
    with pytest.raises(CorpusChanged):
        batch(b, "b2", [b.tmp / "b1"])                                     # not the pilot first
    with pytest.raises(CorpusChanged):
        batch(b, "b2", [b.out])                                            # b2 was drawn after b1


def test_an_unfinished_pilot_is_refused(world):
    b = world
    c = cj(b.out); c["stopped"] = "limit"
    (b.out / "corpus.json").write_text(json.dumps(c), encoding="utf-8")
    fk = fake(b)
    with pytest.raises(CorpusChanged) as e:
        batch(b, "b1", [b.out], fk=fk)
    assert "pilot" in str(e.value) and fk.requested == [] and registry(b) == []


def test_every_batch_is_of_the_same_size(world):
    b = world
    batch(b, "b1", [b.out], size=5)
    with pytest.raises(CorpusChanged) as e:
        batch(b, "b2", [b.out, b.tmp / "b1"], size=4)
    assert "size" in str(e.value) and registry(b)[-1]["folder"] == "b1"
    batch(b, "b2", [b.out, b.tmp / "b1"], size=5)


def test_the_command_uses_the_protocols_size(world, monkeypatch, capsys):
    from table_check.__main__ import main
    b = world
    use(monkeypatch, fake(b))
    main(args(b, "b1", b.out))
    assert "of 14" in capsys.readouterr().out and cj(b.tmp / "b1")["batch_size"] == 14


# ---- register: paths and the lock ----

def test_a_new_folder_with_a_registered_name_elsewhere_is_not_a_resume(world):
    b = world
    batch(b, "b1", [b.out])
    other = b.tmp / "elsewhere"
    other.mkdir()
    fk = fake(b)
    with pytest.raises(CorpusChanged) as e:                                # same name, other place, same chain
        draw_batch(b.out, other / "b1", [b.out], 5, b.cproto, b.crec, fk, 100, now=NOW)
    assert "registry" in str(e.value) and fk.requested == [] and not (other / "b1").exists()
    assert [x["path"] for x in registry(b)] == [str((b.tmp / "b1").resolve())]
    # the full chain makes it a new batch, with its own path
    draw_batch(b.out, other / "b1", [b.out, b.tmp / "b1"], 5, b.cproto, b.crec, fake(b), 100, now=NOW)
    assert [x["index"] for x in registry(b)] == [1, 2] and registry(b)[1]["path"] == str((other / "b1").resolve())


def test_the_same_folder_by_another_spelling_is_a_resume(world):
    b = world
    batch(b, "b1", [b.out], limit=2)
    draw_batch(b.out, b.tmp / "x" / ".." / "b1", [b.out], 5, b.cproto, b.crec, fake(b), 100, now=NOW)
    assert [x["index"] for x in registry(b)] == [1]


def test_the_register_is_locked_while_it_is_read_and_written(world):
    import sqlite3
    b = world
    held = sqlite3.connect(b.out / "batches-drawn.lock", timeout=0, isolation_level=None)
    held.execute("BEGIN EXCLUSIVE")                                        # another draw is in the register
    fk = fake(b)
    from table_check.batch import RunInProgress
    with pytest.raises(RunInProgress):
        batch(b, "b1", [b.out], fk=fk)
    assert fk.requested == [] and registry(b) == [] and not (b.tmp / "b1").exists()
    held.close()
    batch(b, "b1", [b.out])                                                # free again
    assert [x["index"] for x in registry(b)] == [1]


def test_the_register_lock_is_not_the_download_lock(world):
    import sqlite3
    b = world
    held = sqlite3.connect(b.out / "run.lock", timeout=0, isolation_level=None)   # the pilot's download lock
    held.execute("BEGIN EXCLUSIVE")
    batch(b, "b1", [b.out])
    held.close()
    assert [x["index"] for x in registry(b)] == [1]
