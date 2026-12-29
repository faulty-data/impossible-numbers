import hashlib
import json
import os
import urllib.parse
from pathlib import Path

import pytest

from cited_order.__main__ import DrawError, PROTOCOL, draw, main
from cited_order.counts import CountsError, normal_doi, read_counts
from cited_order.order import cited_order, cited_order_groups
from table_check.corpus.fetch import FetchError, FetchResult

KEY = "sekretkey123"


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", KEY)


class Api:
    """Answers any works request from a table of counts, and records the URLs asked."""

    def __init__(self, counts, status=200, extra=(), meta=None):
        self.counts, self.status, self.extra, self.meta, self.urls = counts, status, list(extra), meta, []

    def get(self, url, *, max_bytes):
        self.urls.append(url)
        parts = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parts.query)
        assert query["api_key"] == [KEY]
        if "filter" not in query:
            doi = urllib.parse.unquote(parts.path).split("https://doi.org/", 1)[1]
            body, status = {"cited_by_count": self.counts.get(doi)}, 200 if doi in self.counts else 404
        else:
            name, values = query["filter"][0].split(":", 1)
            works = []
            for v in values.split("|"):
                if v in self.counts:
                    full = {"id": "https://openalex.org/" + v} if name == "openalex_id" else \
                        {"id": "https://openalex.org/W1", "doi": "https://doi.org/" + v.upper()}
                    works.append({**full, "cited_by_count": self.counts[v]})
            works += self.extra
            page = int(query.get("page", ["1"])[0])
            meta = {"count": len(works)} if self.meta is None else self.meta
            body, status = {"meta": meta, "results": works[50 * (page - 1):50 * page]}, self.status
        return FetchResult(status, "application/json", json.dumps(body).encode(), "api.openalex.org")


class Boom:
    def __init__(self, exc):
        self.exc = exc

    def get(self, url, *, max_bytes):
        raise self.exc(url)


def test_order_ties_keep_seeded_order_and_missing_or_none_is_zero():
    ids = ["a", "b", "c", "d", "e", "f"]
    counts = {"b": 5, "c": None, "d": 5, "e": 9, "f": 0}
    assert cited_order(ids, counts) == ["e", "b", "d", "a", "c", "f"]
    assert cited_order(ids, {}) == ids


def test_groups_are_ordered_within_themselves():
    assert cited_order_groups([["a", "b"], ["c", "d"]], {"b": 1, "c": 2, "d": 100}) == ["b", "a", "d", "c"]


def test_batches_of_50_and_the_counts_file(tmp_path):
    ids = [f"W{i}" for i in range(1, 121)]
    api = Api({i: int(i[1:]) for i in ids if i != "W7"})
    out = tmp_path / "c.jsonl"
    counts = read_counts(ids, key_kind="openalex", fetcher=api, out_path=out)
    assert len(api.urls) == 3 and "per_page=50" in api.urls[0]
    assert [len(urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)["filter"][0].split("|"))
            for u in api.urls] == [50, 50, 20]
    assert counts["W7"] is None and counts["W120"] == 120
    data = out.read_bytes()
    assert b"\r" not in data and KEY.encode() not in data
    rows = [json.loads(line) for line in data.decode().splitlines()]
    assert rows[0] == {"id": "W1", "cited_by_count": 1} and rows[6] == {"id": "W7", "cited_by_count": None}
    assert len(rows) == 120
    with pytest.raises(FileExistsError):
        read_counts(ids, key_kind="openalex", fetcher=api, out_path=out)
    assert len(api.urls) == 3


def test_dois_are_compared_bare_and_lower_case_and_paged(tmp_path):
    dup = {"doi": "https://doi.org/10.1/a", "cited_by_count": 9}
    api = Api({"10.1/a": 3, "10.1/b,c": 4}, extra=[dup] * 60)
    counts = read_counts(["https://doi.org/10.1/A", "10.1/b,c", "10.1/d,e"], key_kind="doi", fetcher=api,
                         out_path=tmp_path / "c.jsonl")
    assert counts == {"10.1/a": 9, "10.1/b,c": 4, "10.1/d,e": None}
    assert len(api.urls) == 4                       # two pages of the list, two DOIs asked alone


@pytest.mark.parametrize("fetcher", [
    Boom(RuntimeError), Boom(lambda url: FetchError("connection")),
    Api({}, status=403), Api({}, status=429)])
def test_a_failed_read_writes_nothing_and_never_shows_the_key(tmp_path, fetcher):
    with pytest.raises(CountsError) as caught:
        read_counts(["W1"], key_kind="openalex", fetcher=fetcher, out_path=tmp_path / "c.jsonl", sleep=lambda s: None)
    assert KEY not in str(caught.value) + repr(caught.value)
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    assert list(tmp_path.iterdir()) == []


def test_no_key_asks_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENALEX_API_KEY")
    api = Api({})
    with pytest.raises(CountsError):
        read_counts(["W1"], key_kind="openalex", fetcher=api, out_path=tmp_path / "c.jsonl")
    assert api.urls == []


@pytest.mark.parametrize("written", [
    "10.1/ab", "10.1/AB", "https://doi.org/10.1/ab", "http://doi.org/10.1/ab", "https://dx.doi.org/10.1/Ab",
    "http://dx.doi.org/10.1/ab", "doi:10.1/ab", "DOI: 10.1/ab", " doi:https://doi.org/10.1/ab "])
def test_every_way_of_writing_a_doi_is_one_doi(written):
    assert normal_doi(written) == "10.1/ab"


@pytest.mark.parametrize("api, why", [
    (Api({"W1": 1}, meta={"count": 2}), "short page"),           # fewer than asked, and more said to remain
    (Api({}, meta={"count": 1}), "short page"),
    (Api({"W1": 1}, meta={}), "how many"),
    (Api({"W1": 1}, meta="none"), "how many")])
def test_a_short_page_or_no_meta_is_refused(tmp_path, api, why):
    with pytest.raises(CountsError, match=why):
        read_counts(["W1", "W2"], key_kind="openalex", fetcher=api, out_path=tmp_path / "c.jsonl")
    assert list(tmp_path.iterdir()) == []


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _lines(path, rows):
    path.write_bytes("".join(json.dumps(r) + "\n" for r in rows).encode())


def _pool(tmp_path, pool, order, candidates=(), part=None, name="corpus"):
    corpus = tmp_path / name
    corpus.mkdir()
    _lines(corpus / "candidates.jsonl", candidates)
    harvest = {} if pool == "pool1" else {"pool": pool, **({"part": part} if part else {})}
    harvest["candidates_sha256"] = _sha(corpus / "candidates.jsonl")
    (corpus / "harvest.json").write_text(json.dumps(harvest), encoding="utf-8")
    (corpus / "sample.json").write_text(json.dumps(
        {"order": order, "candidates_sha256": _sha(corpus / "candidates.jsonl")}), encoding="utf-8")
    return corpus


def _batch(tmp_path, corpus, name, ids):
    d = tmp_path / name
    d.mkdir()
    _lines(d / "papers.jsonl", [{"paper_id": i, "rank": n} for n, i in enumerate(ids, 1)])
    (d / "corpus.json").write_text(json.dumps(
        {"papers_sha256": _sha(d / "papers.jsonl"), "sample_sha256": _sha(corpus / "sample.json")}), encoding="utf-8")
    with open(corpus / "batches-drawn.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"path": str(d)}) + "\n")
    return d


def _record(folder, name):
    return json.loads((folder / "cited-order" / f"order-{name}.json").read_bytes())


def test_draw_leaves_out_tried_papers_and_records_the_order(tmp_path):
    corpus = _pool(tmp_path, "pool2", ["W1", "W2", "W3", "W4", "W5"])
    b1 = _batch(tmp_path, corpus, "b1", ["W1"])
    b2 = _batch(tmp_path, corpus, "b2", ["W2"])
    api, home = Api({"W3": 1, "W5": 8, "W1": 100}), corpus / "cited-order"
    with pytest.raises(DrawError, match="b2"):
        draw("pool2", corpus / "sample.json", [b1], fetcher=api)
    assert api.urls == []
    draw("pool2", corpus / "sample.json", [b1, b2], fetcher=api)
    data = (home / "order-pool2.json").read_bytes()
    record = _record(corpus, "pool2")
    assert record["order"] == ["W5", "W3", "W4"]
    assert record["excluded"] == [{"folder": "b1", "ids": ["W1"]}, {"folder": "b2", "ids": ["W2"]}]
    assert record["counts_sha256"] == _sha(home / "counts-pool2.jsonl")
    assert record["seeded_sha256"] == _sha(corpus / "sample.json")
    assert record["pool"] == "pool2" and record["read_utc"].endswith("Z")
    assert record["with_count"] == 2 and record["without_count"] == 1 and record["no_key"] == []
    assert b"\r" not in data
    assert sorted(p.name for p in home.iterdir()) == ["counts-pool2.jsonl", "order-pool2.json"]
    assert all(KEY.encode() not in p.read_bytes() for p in home.iterdir())


def test_the_record_blocks_a_rerun_and_there_is_no_out_option(tmp_path):
    corpus = _pool(tmp_path, "pool2", ["W1", "W2"])
    api = Api({})
    draw("pool2", corpus / "sample.json", [], fetcher=api)
    asked = len(api.urls)
    with pytest.raises(DrawError, match="twice"):
        draw("pool2", corpus / "sample.json", [], fetcher=api)
    (corpus / "cited-order" / "counts-pool2.jsonl").unlink()
    with pytest.raises(DrawError, match="twice"):
        draw("pool2", corpus / "sample.json", [], fetcher=api)
    assert len(api.urls) == asked
    with pytest.raises(SystemExit):
        main(["draw", "--pool", "pool2", "--seeded", str(corpus / "sample.json"), "--out", str(tmp_path)],
             make=lambda: api)


def test_a_batch_folders_copy_of_the_sample_is_refused(tmp_path):
    corpus = _pool(tmp_path, "pool2", ["W1"])
    (corpus / "corpus.json").write_text(json.dumps({"batch_size": 500}), encoding="utf-8")
    api = Api({})
    with pytest.raises(DrawError, match="batch folder"):
        draw("pool2", corpus / "sample.json", [], fetcher=api)
    assert api.urls == []


def test_a_counts_file_without_a_record_is_replaced(tmp_path):
    corpus = _pool(tmp_path, "pool2", ["W1", "W2"])
    home = corpus / "cited-order"
    home.mkdir()
    (home / "counts-pool2.jsonl").write_bytes(b"half a li")
    draw("pool2", corpus / "sample.json", [], fetcher=Api({"W2": 4}))
    assert _record(corpus, "pool2")["counts_sha256"] == _sha(home / "counts-pool2.jsonl")
    assert b"half" not in (home / "counts-pool2.jsonl").read_bytes()


@pytest.mark.parametrize("stop_at", [1, 2])
def test_an_interrupted_write_leaves_no_record_and_can_be_run_again(tmp_path, monkeypatch, stop_at):
    corpus = _pool(tmp_path, "pool2", ["W1", "W2"])
    home = corpus / "cited-order"
    real, renamed = os.replace, []

    def replace(a, b):
        if Path(b).parent == home and not Path(b).name.startswith(".tmp-"):
            renamed.append(Path(b).name)
            if len(renamed) == stop_at:
                raise KeyboardInterrupt
        real(a, b)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(KeyboardInterrupt):
        draw("pool2", corpus / "sample.json", [], fetcher=Api({}))
    assert renamed == ["counts-pool2.jsonl", "order-pool2.json"][:stop_at]        # counts first, record last
    assert not (home / "order-pool2.json").exists()
    assert not list(home.glob(".tmp-*order*"))
    monkeypatch.setattr(os, "replace", real)
    draw("pool2", corpus / "sample.json", [], fetcher=Api({"W2": 1}))
    assert _record(corpus, "pool2")["order"] == ["W2", "W1"]


def test_draw_pool5_has_one_record_for_each_part_and_lists_papers_with_no_doi(tmp_path):
    corpus = _pool(tmp_path, "pool5", ["PMC1", "PMC2", "PMC3"],
                   [{"paper_id": "PMC1", "doi": "https://dx.doi.org/10.1/X"}, {"paper_id": "PMC2", "doi": None},
                    {"paper_id": "PMC3", "doi": "doi:10.1/y"}], part="part1")
    sample, api = corpus / "sample.json", Api({"10.1/y": 2, "10.1/x": 1})
    for part, why in ((None, "needs --part"), ("part2", "not part2")):
        with pytest.raises(DrawError, match=why):
            draw("pool5", sample, [], part=part, fetcher=api)
    assert api.urls == []
    draw("pool5", sample, [], part="part1", fetcher=api)
    record = _record(corpus, "pool5-part1")
    assert record["order"] == ["PMC3", "PMC1", "PMC2"] and record["part"] == "part1"
    assert record["no_key"] == ["PMC2"] and "counted as 0" in record["no_key_note"]
    assert record["with_count"] == 2 and record["without_count"] == 1
    assert (corpus / "cited-order" / "counts-pool5-part1.jsonl").is_file()


def test_the_register_is_matched_by_full_path_not_by_name(tmp_path):
    corpus = _pool(tmp_path, "pool2", ["W1", "W2"])
    _batch(tmp_path, corpus, "b1", ["W1"])
    (tmp_path / "other").mkdir()
    same_name = tmp_path / "other" / "b1"
    same_name.mkdir()
    _lines(same_name / "papers.jsonl", [])
    with pytest.raises(DrawError, match="missing"):
        draw("pool2", corpus / "sample.json", [same_name], fetcher=Api({}))


def test_draw_refuses_another_pools_sample_and_a_changed_folder(tmp_path):
    corpus = _pool(tmp_path, "pool2", ["W1", "W2"])
    with pytest.raises(DrawError, match="pool2"):
        draw("pool3", corpus / "sample.json", [], fetcher=Api({}))
    b1 = _batch(tmp_path, corpus, "b1", ["W1"])
    _lines(b1 / "papers.jsonl", [])
    with pytest.raises(DrawError, match="checksum"):
        draw("pool2", corpus / "sample.json", [b1], fetcher=Api({}))


def test_draw_pool8_keeps_the_top_group_first(tmp_path):
    rows = ["rank\tgroup\tdoi\tpmcid\tyear\tlicence"] + [
        f"{i}\t{'top' if i <= 95 else 'other'}\t10.5555/example.{i}\tPMC{9000000 + i}\t2020\tCC-BY" for i in range(1, 1609)]
    posted = ("\n".join(rows) + "\n").encode()            # a made-up list: 95 in the top group, 1,513 after it

    def copy(name, data=posted):          # the record goes beside the list, so a copy of the protocol folder
        (tmp_path / name / "pool8").mkdir(parents=True)
        (tmp_path / name / "pool8" / "list.tsv").write_bytes(data)
        (tmp_path / name / "protocol.toml").write_text(
            f'[pool8]\nkept_list = "pool8/list.tsv"\nkept_list_sha256 = "{hashlib.sha256(posted).hexdigest()}"\n', encoding="utf-8")
        return tmp_path / name / "pool8" / "list.tsv", tmp_path / name / "protocol.toml"

    def run(name, api, data=posted):
        listed, protocol = copy(name, data)
        return draw("pool8", listed, [], fetcher=api, protocol=protocol)

    first = run("a", Api({}))
    assert first["group_sizes"] == [95, 1513]
    api = Api({first["order"][94]: 5, first["order"][-1]: 50})
    second = run("b", api)
    assert second["order"][0] == first["order"][94] and second["order"][95] == first["order"][-1]
    with pytest.raises(DrawError, match="kept one"):
        run("c", api, posted + b"x")


@pytest.mark.parametrize("files", [("papers.jsonl",), ("downloads",), ("registered",)])
def test_a_copy_of_the_sample_in_a_batch_folder_without_corpus_json_is_refused(tmp_path, files):
    corpus = _pool(tmp_path, "pool2", ["W1"])
    half = _pool(tmp_path, "pool2", ["W1"], name="half")        # an interrupted batch holds the same three files
    if files == ("registered",):
        _lines(corpus / "batches-drawn.jsonl", [{"path": str(half)}])
    elif files == ("downloads",):
        (half / "downloads").mkdir()
    else:
        _lines(half / "papers.jsonl", [])
    api = Api({})
    with pytest.raises(DrawError, match="batch folder"):
        draw("pool2", half / "sample.json", [], fetcher=api)
    assert api.urls == [] and not (half / "cited-order").exists()


def test_a_second_folder_cannot_hold_a_second_record(tmp_path):
    corpus = _pool(tmp_path, "pool2", ["W1"])
    copy = _pool(tmp_path, "pool2", ["W1"], name="copy")
    draw("pool2", corpus / "sample.json", [], fetcher=Api({}))
    api = Api({})
    with pytest.raises(DrawError, match="in the folder corpus"):
        draw("pool2", copy / "sample.json", [], fetcher=api)
    assert api.urls == []


def test_a_sample_that_does_not_match_its_harvest_is_refused(tmp_path):
    corpus = _pool(tmp_path, "pool2", ["W1"])
    (corpus / "harvest.json").write_text(json.dumps({"pool": "pool2", "candidates_sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(DrawError, match="belong together"):
        draw("pool2", corpus / "sample.json", [], fetcher=Api({}))


def test_the_command(tmp_path, capsys):
    corpus = _pool(tmp_path, "pool1", ["W1", "W2"])
    args = ["draw", "--pool", "pool1", "--seeded", str(corpus / "sample.json")]
    assert main(args, make=lambda: Api({"W2": 3})) == 0
    assert main(args, make=lambda: Api({})) == 2
    shown = capsys.readouterr()
    assert KEY not in shown.out + shown.err
