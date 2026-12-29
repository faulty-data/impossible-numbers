"""The next batch of a pool, taken in the order its record holds (protocol 2.1, item 11).

Pools 1 to 4: table_check is pinned by the frozen record and its walk (corpus/nextbatch.py) takes the order from
the sample and resumes by seeded rank, so the walk is repeated here over the recorded order. Everything else is
table_check's own, imported: the checks of the sample and of the earlier folders, the register of batches, the
download, the licence reading and the screens. A row's "rank" stays the paper's place in sample.json, so the
later steps read the folder unchanged.

Pool 5: medical_pool.batch.draw_batch, given the recorded order."""
from __future__ import annotations

import json
from pathlib import Path

from table_check import batch as locks
from table_check.corpus import nextbatch, utc_stamp, write_json, write_jsonl
from table_check.corpus.download import download_one, request_url
from table_check.corpus.fetch import make_fetcher
from table_check.corpus.hand import hand_slots, host_of, load_hand_rules, on_hand_host
from table_check.corpus.openalex import PARTS
from table_check.corpus.run import (REFUSED_AFTER, _ACCEPTING, _CANDIDATE_FIELDS, _MARKER_FIELDS, _REFUSALS,
                                    _add_subfield, _licence_of, _pdf_screen_of, _pdf_text_reader, _read_json,
                                    _utc_now, check_drawn_sample)
from table_check.llm.ledger import SAFE_ID

from .common import FOLDER, DrawError, _check_home, _check_part, _sha, _tried


def recorded_order(pool: str, part, seeded: Path):
    """The record of the pool's order, and the note a batch keeps of it. Refused when there is no record or the
    seeded file is no longer the one the record was drawn from."""
    _check_part(pool, part, seeded)
    name = pool if part is None else f"{pool}-{part}"
    path = seeded.parent / FOLDER / f"order-{name}.json"
    if not path.is_file():
        raise DrawError(f"{name} has no record of its cited order; draw the order first")
    data = path.read_bytes()
    record = json.loads(data)
    if record["pool"] != pool or record["part"] != part:
        raise DrawError(f"the record is not of {name}")
    if record["seeded_sha256"] != _sha(seeded.read_bytes()):
        raise DrawError("the seeded file changed after the cited order was drawn from it")
    _check_home(seeded, name)
    return record, {"order_record": path.name, "order_record_sha256": _sha(data)}


def _left_to_draw(record: dict, order: list, tried: set) -> list:
    """The recorded order without the tried papers, after checking it covers exactly what is left of the pool."""
    cited = record["order"]
    if len(set(cited)) != len(cited) or set(cited) - set(order) or set(order) - tried - set(cited):
        raise DrawError("the recorded order does not cover the papers of the sample that are left")
    return [p for p in cited if p not in tried]


def _new_folder(out: Path, others) -> None:
    here = out.resolve()
    for d in others:
        d = Path(d).resolve()
        if here == d or d in here.parents or here in d.parents:
            raise DrawError("the batch folder must be a new folder, not the corpus folder or an --after folder")


def batch_medical(part, seeded, after_dirs, batch_dir, size: int, fetcher=None, max_downloads=None) -> dict:
    """A batch of pool 5. A finished folder is not drawn again; an unfinished one is carried on. What was tried is
    worked out under medical_pool's lock, so two runs cannot take the same papers."""
    from medical_pool.batch import draw_batch

    seeded, out = Path(seeded).resolve(), Path(batch_dir)
    if seeded.name != "sample.json":
        raise DrawError("--seeded must be the pool's sample.json")
    record, note = recorded_order("pool5", part, seeded)
    _new_folder(out, [seeded.parent, *after_dirs])

    def walk() -> list:
        registry = seeded.parent / "batches-drawn.jsonl"
        if registry.exists():
            for line in registry.read_text(encoding="utf-8").split("\n"):
                entry = json.loads(line) if line.strip() else None
                if entry and entry.get("state") != "drawing" and Path(entry["path"]).resolve() == out.resolve():
                    raise DrawError("this folder has already been drawn")
        sample_bytes = seeded.read_bytes()
        tried = {i for t in _tried(after_dirs, seeded, "pool5", _sha(sample_bytes), unfinished=out) for i in t["ids"]}
        return _left_to_draw(record, json.loads(sample_bytes)["order"], tried)

    return draw_batch(seeded.parent, out, size, fetcher, order=walk, note={"cited_order": note},
                      max_downloads=max_downloads)


def batch_pools_1_to_4(pool: str, seeded, after_dirs, batch_dir, size: int, protocol_path, record_path, fetcher,
                       max_downloads: int | None = None, now=_utc_now, part=None) -> nextbatch.BatchSummary:
    """As table_check.corpus.nextbatch.draw_batch, with the papers taken in the recorded order."""
    after_dirs = list(after_dirs)
    if not after_dirs:
        raise DrawError("at least one --after folder is needed")
    seeded, out = Path(seeded).resolve(), Path(batch_dir)
    if seeded.name != "sample.json":
        raise DrawError("--seeded must be the pool's sample.json")
    corpus = seeded.parent
    record, note = recorded_order(pool, part, seeded)
    _new_folder(out, [corpus, *after_dirs])
    drawn = check_drawn_sample(corpus, protocol_path, record_path)
    if (drawn.pool or "pool1") != pool:
        raise DrawError(f"the seeded file is of {drawn.pool or 'pool1'}, not {pool}")
    order, by_id, priority, metadata_screens = drawn.order, drawn.by_id, drawn.priority, drawn.metadata_screens
    hand = load_hand_rules(protocol_path)
    if hand is None:
        raise DrawError("the protocol has no [hand] table: a batch needs it to know which hosts to pass over")
    slots = frozenset(hand_slots(order, by_id, hand))
    after, seen, _ = nextbatch._earlier(after_dirs, _sha(drawn.sample_bytes), order, slots, hand, size, drawn.pool)
    if (out / "corpus.json").exists():
        have = _read_json(out / "corpus.json", "corpus.json")
        if have.get("after") != after or have.get("batch_size") != size or have.get("cited_order") != note:
            raise DrawError("this folder was drawn with other --after folders, another size or another order")
    walk = _left_to_draw(record, order, seen)
    rank_of = {p: i for i, p in enumerate(order, start=1)}
    reader = _pdf_text_reader()
    with nextbatch._register_lock(corpus):
        paths = [e["path"] for e in nextbatch._registry(corpus)]
        here = str(out.resolve())
        expected = [str(corpus)] + (paths[:paths.index(here)] if here in paths else paths)
        if [str(Path(d).resolve()) for d in after_dirs] != expected:
            raise DrawError("the --after folders are not the pilot and every batch in the registry before this "
                            "one, in the registry's order")
        if here not in paths:             # first draw of this folder: written down before any request is made
            nextbatch._register(corpus, out, len(paths) + 1, now)
    out.mkdir(parents=True, exist_ok=True)
    lock = locks._take_lock(out)
    try:
        nextbatch._copy_inputs(corpus, out)
        rows: list[dict] = []
        accepted = requests = 0
        refusals: dict[str, int] = {}          # refusals in a row, per host asked, in the order walked
        stopped = None
        pdf_screens: dict[str, int] | None = {} if priority is not None else None
        full = False
        for pid in walk:
            c = by_id.get(pid)
            if c is None or not SAFE_ID.fullmatch(pid):
                raise DrawError("the sample names a paper that is not a candidate")
            mpath = out / "downloads" / f"{pid}.json"
            host = host_of(request_url(c.pdf_url))
            if on_hand_host(c, hand):
                marker = {"outcome": "hand_host"}
            elif mpath.exists():
                marker = _read_json(mpath, f"{pid}.json")
                if not isinstance(marker.get("outcome"), str) or marker.get("paper_id") != pid:
                    raise DrawError(f"{pid}.json is not a download record")
                if marker["outcome"] == "ok":
                    try:
                        got = _sha((out / "pdf" / f"{pid}.pdf").read_bytes())
                    except OSError:
                        got = None
                    if got is None or got != marker.get("sha256"):
                        raise DrawError(f"{pid}.pdf changed after it was downloaded")
                if host is not None:
                    refusals[host] = refusals.get(host, 0) + 1 if marker["outcome"] in _REFUSALS else 0
            elif host is not None and refusals.get(host, 0) >= REFUSED_AFTER:
                marker = {"outcome": "host_refused"}
            else:
                if max_downloads is not None and requests >= max_downloads:
                    stopped = "limit"
                    break
                marker = download_one(c, fetcher, out, now)
                requests += 1
                if host is not None:
                    refusals[host] = refusals.get(host, 0) + 1 if marker["outcome"] in _REFUSALS else 0
            codes = finding = None
            if marker.get("outcome") == "ok":
                codes, finding = _licence_of(out, c)
                if priority is not None:
                    key = f"{metadata_screens[pid].cls}->{_pdf_screen_of(out, c, priority.terms)['class']}"
                    pdf_screens[key] = pdf_screens.get(key, 0) + 1
            ok = finding in _ACCEPTING
            accepted += ok
            row = {"rank": rank_of[pid], "paper_id": pid}
            row.update({k: getattr(c, k) for k in _CANDIDATE_FIELDS})
            row.update({k: marker.get(k) for k in _MARKER_FIELDS})
            row.update(licence_pdf=codes, licence_finding=finding, accepted=ok)
            _add_subfield(row, c)
            rows.append(row)
            if accepted >= size:
                full = True
                break
        if not full and stopped is None:
            stopped = "exhausted"
        by_outcome: dict[str, int] = {}
        passed: dict[str, dict[str, int]] = {"hand_host": {}, "host_refused": {}}
        for r in rows:
            by_outcome[r["outcome"]] = by_outcome.get(r["outcome"], 0) + 1
            if r["outcome"] in passed:
                h = host_of(request_url(r["pdf_url"])) or "(no host)"
                passed[r["outcome"]][h] = passed[r["outcome"]].get(h, 0) + 1
        by_outcome = dict(sorted(by_outcome.items()))
        passed = {k: dict(sorted(v.items())) for k, v in passed.items()}
        first, last = (rows[0]["rank"], rows[-1]["rank"]) if rows else (None, None)
        write_jsonl(out / "papers.jsonl", rows)
        extra = {}
        if drawn.pool == "pool3":
            extra = {"by_part": {"considered": {p: sum(1 for r in rows if r["part"] == p) for p in PARTS},
                                 "accepted": {p: sum(1 for r in rows if r["part"] == p and r["accepted"])
                                              for p in PARTS}}}
        write_json(out / "corpus.json", {
            "sample_sha256": _sha(drawn.sample_bytes), "sample_size": drawn.size,
            "considered": len(rows), "accepted": accepted, "by_outcome": by_outcome,
            "stopped": stopped, "papers_sha256": _sha((out / "papers.jsonl").read_bytes()),
            "pdf_text_reader": reader,
            "us_screen_pdf": dict(sorted(pdf_screens.items())) if pdf_screens is not None else None,
            "hand": None, "host_refused": passed["host_refused"],
            "batch_size": size, "first_rank": first, "last_rank": last, "after": after,
            "passed_over_by_host": passed, **extra, "cited_order": note, "updated_utc": utc_stamp(now())})
        return nextbatch.BatchSummary(size, len(rows), accepted, requests, stopped, by_outcome, first, last, passed)
    finally:
        lock.close()
