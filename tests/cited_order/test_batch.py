import json
import socket

import pytest

from cited_order.__main__ import draw, main
from cited_order.batch import batch_medical, batch_pools_1_to_4
from cited_order.common import DrawError
from medical_pool import batch as medical
from table_check.batch import RunInProgress
from table_check.corpus.fetch import FakeFetcher, FetchResult
from table_check.corpus.openalex import Candidate, candidate_to_dict
from table_check.corpus.run import load_record, verify_corpus
from table_check.protocol import ProtocolNotPosted
from tests.corpus.test_hand_download import NOW
from tests.corpus.test_nextbatch import amended, batch as seeded_batch, cj, fake, sha, world  # noqa: F401
from tests.corpus.test_pools34_sample import serve, world3  # noqa: F401

from .test_cited_order import Api


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("a test tried to use the network")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setenv("OPENALEX_API_KEY", "sekretkey123")


# ---- pools 1 to 4 ----

def cite(b, after, ranks, pool="pool1"):
    """A record whose cited order starts with the papers at ``ranks``, in that order; the rest follow by seed."""
    counts = {b.order[r - 1]: 1000 - i for i, r in enumerate(ranks)}
    draw(pool, b.out / "sample.json", after, fetcher=Api(counts))


def cited(b, name, after, size=3, fk=None, **kw):
    fk = fk or fake(b)
    s = batch_pools_1_to_4("pool1", b.out / "sample.json", after, b.tmp / name, size, b.cproto, b.crec, fk, now=NOW, **kw)
    return s, fk


def ranks(d):
    return [r["rank"] for r in load_record(d)]


def test_the_batch_walks_the_cited_order_skips_tried_ids_and_stops_at_size(world):
    b = world
    cite(b, [b.out], [44, 14, 40, 32, 29, 13])          # 14 answers 404; 32 sits on the hand host
    s, fk = cited(b, "c1", [b.out])
    d = b.tmp / "c1"
    assert ranks(d) == [44, 14, 40, 32, 29] and (s.accepted, s.requests, s.stopped) == (3, 4, None)
    assert [r["outcome"] for r in load_record(d)] == ["ok", "http_404", "ok", "hand_host", "ok"]
    assert fk.requested == [b.urls[b.order[r - 1]] for r in (44, 14, 40, 29)]
    c = cj(d)
    record = b.out / "cited-order" / "order-pool1.json"
    assert c["cited_order"] == {"order_record": "order-pool1.json", "order_record_sha256": sha(record)}
    assert c["batch_size"] == 3 and c["after"] == [sha(b.out / "corpus.json")]
    assert c["papers_sha256"] == sha(d / "papers.jsonl")
    assert verify_corpus(d)[0] == []

    s2, fk2 = cited(b, "c2", [b.out, d])                # the next batch: nothing tried twice
    assert ranks(b.tmp / "c2")[:2] == [13, 16]
    first = {r["paper_id"] for folder in (b.out, d) for r in load_record(folder)}
    assert not first & {r["paper_id"] for r in load_record(b.tmp / "c2")}


def test_an_earlier_seeded_batch_is_skipped_too(world):
    b = world
    seeded_batch(b, "b1", [b.out])                                    # ranks 13 to 33 in seeded order
    cite(b, [b.out, b.tmp / "b1"], [44, 40])
    cited(b, "c1", [b.out, b.tmp / "b1"], size=5)
    assert ranks(b.tmp / "c1")[:2] == [44, 40] and min(ranks(b.tmp / "c1")) == 34


def test_a_finished_batch_run_again_asks_nothing(world):
    b = world
    cite(b, [b.out], [44, 40, 29])
    cited(b, "c1", [b.out])
    before = (b.tmp / "c1" / "papers.jsonl").read_bytes()
    s, fk = cited(b, "c1", [b.out])
    assert fk.requested == [] and s.requests == 0 and (b.tmp / "c1" / "papers.jsonl").read_bytes() == before


def test_a_seeded_order_folder_is_not_carried_on_in_cited_order(world):
    b = world
    seeded_batch(b, "b1", [b.out])
    cite(b, [b.out, b.tmp / "b1"], [44])
    with pytest.raises(DrawError, match="another order"):
        cited(b, "b1", [b.out], size=5)


def test_a_missing_record_is_refused(world):
    b = world
    fk = fake(b)
    with pytest.raises(DrawError, match="no record"):
        cited(b, "c1", [b.out], fk=fk)
    assert fk.requested == [] and not (b.tmp / "c1").exists()


def test_a_changed_seeded_file_is_refused(world):
    b = world
    cite(b, [b.out], [44])
    with open(b.out / "sample.json", "ab") as f:
        f.write(b"\n")
    fk = fake(b)
    with pytest.raises(DrawError, match="changed after"):
        cited(b, "c1", [b.out], fk=fk)
    assert fk.requested == [] and not (b.tmp / "c1").exists()


def test_a_drawn_folder_left_out_of_after_is_refused(world):
    b = world
    cite(b, [b.out], [44])
    cited(b, "c1", [b.out])
    fk = fake(b)
    with pytest.raises(DrawError, match="registry"):
        cited(b, "c2", [b.out], fk=fk)
    assert fk.requested == []


def test_a_third_pool_batch_counts_by_part_and_reads_unchanged(world3):
    b = world3
    top = [b.order[-1], b.order[0]]
    draw("pool3", b.out / "sample.json", [], fetcher=Api({top[0]: 9, top[1]: 5}))
    batch_pools_1_to_4("pool3", b.out / "sample.json", [b.out], b.tmp / "c1", 2, b.p, b.rec, serve(b), now=NOW)
    assert [r["paper_id"] for r in load_record(b.tmp / "c1")] == top
    assert sum(cj(b.tmp / "c1")["by_part"]["considered"].values()) == 2
    assert verify_corpus(b.tmp / "c1")[0] == []


def command(b, name, pool="pool1", size="14"):
    return ["batch", "--max-downloads", "100", "--pool", pool, "--seeded", str(b.out / "sample.json"), "--after", str(b.out),
            "--out", str(b.tmp / name), "--size", size, "--protocol", str(b.cproto), "--record", str(b.crec)]


def test_the_command_keeps_corpus_batchs_rules(world, capsys):
    b = world
    cite(b, [b.out], [44])
    assert main(command(b, "c1", size="5"), make=lambda: fake(b)) == 2
    assert "batch size, 14" in capsys.readouterr().err and not (b.tmp / "c1").exists()
    assert main(command(b, "c1"), make=lambda: fake(b)) == 6           # the order runs out before 14 are accepted
    assert "stopped: exhausted" in capsys.readouterr().out
    for pool in ("pool6", "pool8"):
        assert main(command(b, "c2", pool=pool), make=lambda: fake(b)) == 2
        assert "cannot be drawn this way yet" in capsys.readouterr().err


def test_the_command_needs_the_posted_protocol(world, capsys):
    b = world
    cite(b, [b.out], [44])
    b.cproto, b.crec = amended(b.tmp, b, name="h", post=False)
    fk = fake(b)
    assert main(command(b, "c1"), make=lambda: fk) == 2
    assert ProtocolNotPosted.__name__ in capsys.readouterr().err and fk.requested == []


# ---- pool 5 ----

IDS = [f"PMC{i}" for i in range(1, 7)]


@pytest.fixture
def medical_part(tmp_path, monkeypatch):
    hd = tmp_path / "part1"
    hd.mkdir()
    lines = [candidate_to_dict(Candidate(p, f"10.1/{p.lower()}", "t", "2020-01-01", "j", "J", "cc-by", "x",
                                         "publishedVersion", None, None, False, False, "en")) for p in IDS]
    (hd / "candidates.jsonl").write_bytes("".join(json.dumps(x) + "\n" for x in lines).encode())
    csha = sha(hd / "candidates.jsonl")
    (hd / "harvest.json").write_text(json.dumps({"pool": "pool5", "part": "part1", "candidates_sha256": csha}), encoding="utf-8")
    (hd / "sample.json").write_text(json.dumps({"order": IDS, "candidates_sha256": csha}), encoding="utf-8")
    meta = {p: {"is_pmc_openaccess": True, "license_code": "CC BY", "is_retracted": False,
                "pdf_url": f"s3://pmc-oa-opendata/{p}.1/{p}.pdf"} for p in IDS}
    monkeypatch.setattr(medical, "pmc_record", lambda p: (meta[p], None))
    monkeypatch.setattr(medical, "_licence_of", lambda out, c: (["cc-by"], "confirmed"))
    return hd


def s3():
    return FakeFetcher({f"{medical.S3}/{p}.1/{p}.pdf": FetchResult(200, "application/pdf", b"%PDF-1.7 " + p.encode(),
                                                                    "x.org") for p in IDS})


def rows(d):
    return [json.loads(line) for line in (d / "papers.jsonl").read_text(encoding="utf-8").splitlines()]


def registry(hd):
    return [json.loads(line) for line in (hd / "batches-drawn.jsonl").read_text(encoding="utf-8").splitlines()]


def test_the_default_draw_is_unchanged(medical_part, tmp_path):
    hd = medical_part
    rec = medical.draw_batch(hd, tmp_path / "b1", 2, s3())
    assert set(rec) == {"pool", "part", "sample_sha256", "considered", "accepted", "by_outcome", "stopped",
                        "pdf_text_reader", "batch_size", "first_rank", "last_rank", "updated_utc"}
    medical.draw_batch(hd, tmp_path / "b2", 2, s3())
    assert [(r["rank"], r["paper_id"]) for r in rows(tmp_path / "b1") + rows(tmp_path / "b2")] == [
        (1, "PMC1"), (2, "PMC2"), (3, "PMC3"), (4, "PMC4")]
    assert all(set(e) == {"path", "first_rank", "last_rank", "accepted"} for e in registry(hd))


def cite5(hd, after, counts):
    draw("pool5", hd / "sample.json", after, part="part1",
         fetcher=Api({f"10.1/{p.lower()}": n for p, n in counts.items()}))


def test_pool5_walks_the_cited_order_skips_tried_ids_and_stops_at_size(medical_part, tmp_path):
    hd = medical_part
    b1 = tmp_path / "b1"
    medical.draw_batch(hd, b1, 2, s3())                                   # PMC1, PMC2 in seeded order
    cite5(hd, [b1], {"PMC5": 9, "PMC3": 7, "PMC1": 100})
    fk = s3()
    rec = batch_medical("part1", hd / "sample.json", [b1], tmp_path / "c1", 2, fetcher=fk)
    assert [(r["rank"], r["paper_id"]) for r in rows(tmp_path / "c1")] == [(5, "PMC5"), (3, "PMC3")]
    assert rec["accepted"] == 2 and rec["stopped"] is None and len(fk.requested) == 2
    note = json.loads((tmp_path / "c1" / "corpus.json").read_text(encoding="utf-8"))["cited_order"]
    assert note["order_record_sha256"] == sha(hd / "cited-order" / "order-pool5-part1.json")
    assert registry(hd)[-1]["cited"] is True
    batch_medical("part1", hd / "sample.json", [b1, tmp_path / "c1"], tmp_path / "c2", 9, fetcher=s3())
    assert [r["paper_id"] for r in rows(tmp_path / "c2")] == ["PMC4", "PMC6"]
    with pytest.raises(DrawError, match="already been drawn"):
        batch_medical("part1", hd / "sample.json", [b1], tmp_path / "c1", 2, fetcher=s3())
    with pytest.raises(ValueError, match="cited order"):                   # the seeded draw no longer fits
        medical.draw_batch(hd, tmp_path / "b9", 2, s3())


def test_pool5_refuses_a_missing_record_or_a_changed_seeded_file(medical_part, tmp_path):
    hd, fk = medical_part, s3()
    with pytest.raises(DrawError, match="no record"):
        batch_medical("part1", hd / "sample.json", [], tmp_path / "c1", 2, fetcher=fk)
    cite5(hd, [], {})
    with open(hd / "sample.json", "ab") as f:
        f.write(b"\n")
    with pytest.raises(DrawError, match="changed after"):
        batch_medical("part1", hd / "sample.json", [], tmp_path / "c1", 2, fetcher=fk)
    assert fk.requested == [] and not (tmp_path / "c1").exists()


def test_the_pool5_command(medical_part, tmp_path, capsys, monkeypatch):
    hd = medical_part
    cite5(hd, [], {"PMC6": 1})
    args = ["batch", "--pool", "pool5", "--part", "part1", "--seeded", str(hd / "sample.json"),
            "--out", str(tmp_path / "c1"), "--size", "2"]
    with pytest.raises(SystemExit):                                   # --max-downloads is required
        main(args, make=s3)
    args += ["--max-downloads", "9"]
    assert medical.BATCH_SIZE == 500 and main(args, make=s3) == 2
    assert "--size must be 500" in capsys.readouterr().err and not (tmp_path / "c1").exists()
    monkeypatch.setattr(medical, "BATCH_SIZE", 2)
    assert main(args, make=s3) == 0
    assert [r["paper_id"] for r in rows(tmp_path / "c1")] == ["PMC6", "PMC1"]
    assert "accepted: 2 of 2" in capsys.readouterr().out


class During(FakeFetcher):
    """Runs ``meanwhile`` once, in the middle of a walk, at the first download."""

    def __init__(self, meanwhile):
        super().__init__(s3().responses)
        self.meanwhile = meanwhile

    def get(self, url, *, max_bytes):
        meanwhile, self.meanwhile = self.meanwhile, None
        if meanwhile:
            meanwhile()
        return super().get(url, max_bytes=max_bytes)


@pytest.mark.parametrize("cited_run", [False, True])
def test_overlapping_runs_of_pool5_are_refused_and_keep_each_others_entries(medical_part, tmp_path, cited_run):
    hd = medical_part
    if cited_run:
        cite5(hd, [], {"PMC6": 1})

    def draw_one(name, fetcher, after=()):
        if cited_run:
            return batch_medical("part1", hd / "sample.json", list(after), tmp_path / name, 2, fetcher=fetcher)
        return medical.draw_batch(hd, tmp_path / name, 2, fetcher)

    seen = {}

    def meanwhile():
        seen["entry"] = registry(hd)
        other = s3()
        for name in ("b1", "b2"):                              # the same folder and another one
            with pytest.raises(RunInProgress):
                draw_one(name, other)
        assert other.requested == [] and not (tmp_path / "b2").exists()

    draw_one("b1", During(meanwhile))
    assert [e["state"] for e in seen["entry"]] == ["drawing"]
    assert [(e["path"], "state" in e) for e in registry(hd)] == [(str((tmp_path / "b1").resolve()), False)]
    draw_one("b2", s3(), [tmp_path / "b1"])                    # the lock is free again
    assert len(registry(hd)) == 2
    assert not {r["paper_id"] for r in rows(tmp_path / "b1")} & {r["paper_id"] for r in rows(tmp_path / "b2")}


@pytest.mark.parametrize("cited_run", [False, True])
def test_an_unfinished_pool5_folder_must_be_finished_before_another(medical_part, tmp_path, cited_run):
    hd = medical_part
    if cited_run:
        cite5(hd, [], {"PMC6": 1})

    def draw_one(name, limit, after=()):
        fk = s3()
        if cited_run:
            rec = batch_medical("part1", hd / "sample.json", list(after), tmp_path / name, 3, fetcher=fk,
                                max_downloads=limit)
        else:
            rec = medical.draw_batch(hd, tmp_path / name, 3, fk, max_downloads=limit)
        return rec, fk

    rec, fk = draw_one("b1", 1)
    assert rec["stopped"] == "limit" and len(fk.requested) == 1 and registry(hd)[0]["state"] == "drawing"
    with pytest.raises(ValueError, match="b1 is not finished"):
        draw_one("b2", 9, [tmp_path / "b1"])
    rec, fk = draw_one("b1", 9)                                 # carried on: the first paper is not asked again
    assert rec["stopped"] is None and rec["accepted"] == 3 and len(fk.requested) == 2
    assert "state" not in registry(hd)[0]
    assert [r["paper_id"] for r in rows(tmp_path / "b1")] == (["PMC6", "PMC1", "PMC2"] if cited_run
                                                              else ["PMC1", "PMC2", "PMC3"])


def test_the_order_is_not_drawn_while_a_batch_is_unfinished(medical_part, tmp_path):
    hd = medical_part
    medical.draw_batch(hd, tmp_path / "b1", 3, s3(), max_downloads=1)
    with pytest.raises(DrawError, match="not finished"):
        cite5(hd, [tmp_path / "b1"], {})


def test_the_default_draw_of_pool5_is_refused_once_the_order_record_exists(medical_part, tmp_path):
    hd = medical_part
    medical.draw_batch(hd, tmp_path / "b1", 2, s3())
    cite5(hd, [tmp_path / "b1"], {})                           # no cited batch drawn yet
    before = (hd / "batches-drawn.jsonl").read_bytes()
    fk = s3()
    with pytest.raises(ValueError, match="cited_order batch"):
        medical.draw_batch(hd, tmp_path / "b2", 2, fk)
    assert fk.requested == [] and not (tmp_path / "b2").exists()
    assert (hd / "batches-drawn.jsonl").read_bytes() == before
