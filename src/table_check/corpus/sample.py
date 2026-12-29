"""The sample: every eligible candidate ranked by a seeded SHA-256, drawn once per corpus folder."""
from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from table_check.corpus import utc_stamp, write_json, write_jsonl
from table_check.corpus.calibration import CalibrationNotApproved, load_calibration_list
from table_check.corpus.journals import load_journals
from table_check.corpus.openalex import PARTS, Candidate, InvalidWork, candidate_from_dict
from table_check.corpus.harvest import HarvestFailed
from table_check.corpus.pool2 import POOL_NAME, first_pool_ids, load_pool2
from table_check.corpus.pools34 import earlier_pool_ids, load_pool3, load_pool4, third_pool_ids
from table_check.corpus.rules import load_corpus_rules
from table_check.corpus.usdata import load_us_priority, screen_paper
from table_check.protocol import require_frozen_protocol


BATCH_ONLY_POOLS = {"pool2": "second pool", "pool3": "third pool", "pool4": "fourth pool"}
LATER_POOLS = {"pool3": load_pool3, "pool4": load_pool4}      # the pools whose earlier pools are a list of folders


def batch_only_pool(h) -> str | None:
    """The name of a harvest's pool when it is drawn in batches only (the second, third and fourth pools), else None."""
    name = h.get("pool") if isinstance(h, dict) else None
    return name if name in BATCH_ONLY_POOLS else None


class SampleExists(Exception):
    pass


class JournalsNotApproved(Exception):
    pass


class CorpusChanged(ValueError):
    pass


@dataclass(frozen=True)
class SampleSummary:
    candidates: int
    eligible: int
    ineligible: dict
    sample_size: int
    us_counts: dict | None = None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def rank_key(seed: str, paper_id: str) -> str:
    return hashlib.sha256(f"{seed}:{paper_id}".encode("utf-8")).hexdigest()


def ineligible_reason(c: Candidate, rules, exclude=frozenset()) -> str | None:
    if c.paper_id in exclude:
        return "calibration"
    if c.is_retracted:
        return "retracted"
    if c.is_paratext:
        return "paratext"
    if c.licence not in rules.licences:
        return "licence"
    if c.version not in rules.versions:
        return "version"
    if c.pdf_url is None:
        return "no_pdf_url"
    if c.publication_date < rules.from_date:
        return "date"
    return None


def sample_order(candidates, rules, exclude=frozenset()) -> tuple[list[str], dict[str, int]]:
    eligible: list[str] = []
    counts: dict[str, int] = {}
    for c in candidates:
        reason = ineligible_reason(c, rules, exclude)
        if reason is None:
            eligible.append(c.paper_id)
        else:
            counts[reason] = counts.get(reason, 0) + 1
    eligible.sort(key=lambda p: (rank_key(rules.seed, p), p))
    return eligible, counts


def us_screens(candidates, order, priority) -> dict:
    """Paper id to Screen, from each candidate's title and abstract (title alone when there is none)."""
    wanted = set(order)
    return {c.paper_id: screen_paper(c.title, c.abstract, priority.terms)
            for c in candidates if c.paper_id in wanted}


def us_first(order, screens) -> list[str]:
    """The `us` papers in the given order, then all the others in the given order."""
    return ([p for p in order if screens[p].cls == "us"] + [p for p in order if screens[p].cls != "us"])


def alternate_parts(first: list[str], second: list[str]) -> list[str]:
    """first[0], second[0], first[1], second[1], ...; when one list is used up, the rest of the other follows."""
    out: list[str] = []
    for i in range(max(len(first), len(second))):
        out += first[i:i + 1] + second[i:i + 1]
    return out


def sample_plan(candidates, rules, exclude, priority, by_part=False):
    """The order, the ineligible counts and the US screens. With ``by_part`` (the third pool), each part is ordered
    as a pool is (seeded rank, then US first when the protocol says so) and the one order takes priority[0],
    comparison[0], priority[1], ... in turn."""
    order, ineligible = sample_order(candidates, rules, exclude)
    if priority is None:
        screens = None
    else:
        screens = us_screens(candidates, order, priority)
    if not by_part:
        if screens is not None and priority.us_first:
            order = us_first(order, screens)
        return order, ineligible, screens
    part_of = {c.paper_id: c.part for c in candidates}
    parts = [[p for p in order if part_of[p] == name] for name in PARTS]        # the seeded order, split by part
    if screens is not None and priority.us_first:
        parts = [us_first(part, screens) for part in parts]
    return alternate_parts(*parts), ineligible, screens


def read_candidates(out_dir) -> tuple[list[Candidate], dict]:
    out = Path(out_dir)
    try:
        harvest_record = json.loads((out / "harvest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CorpusChanged("harvest.json cannot be read") from None
    if not isinstance(harvest_record, dict) or not isinstance(harvest_record.get("candidates_sha256"), str):
        raise CorpusChanged("harvest.json is not a harvest record")
    try:
        data = (out / "candidates.jsonl").read_bytes()
    except OSError:
        raise CorpusChanged("candidates.jsonl cannot be read") from None
    if hashlib.sha256(data).hexdigest() != harvest_record.get("candidates_sha256"):
        raise CorpusChanged("candidates.jsonl changed after the harvest")
    candidates: list[Candidate] = []
    try:
        for line in data.decode("utf-8").split("\n"):
            if line:
                candidates.append(candidate_from_dict(json.loads(line)))
    except (UnicodeDecodeError, ValueError, InvalidWork):
        raise CorpusChanged("candidates.jsonl cannot be read") from None
    return candidates, harvest_record


def check_harvest_rules(h, rules) -> None:
    """Refuse a harvest record made with another journal list or under other corpus rules."""
    if h.get("journals_sha256") != rules.journals_sha256:
        raise CorpusChanged("the harvest was made with another journal list")
    filtered = h.get("filter_licences")
    if (h.get("from_date") != rules.from_date or h.get("work_type") != rules.work_type
            or not isinstance(filtered, list) or not set(rules.licences) <= set(filtered)):
        raise CorpusChanged("the harvest was made under other corpus rules")


def pool_rules(protocol_path, rules, h):
    """The corpus rules a harvest is sampled under, after the harvest is checked against the protocol. For the
    first pool, the journal list and the [corpus] rules; for the second (amendment 1.2), the [pool2] table and the
    same [corpus] rules, with the seed of [pool2]; for the third and fourth (amendment 1.3 draft), the same with
    the table and seed of [pool3] or [pool4]."""
    name = batch_only_pool(h)
    if name is None:
        check_harvest_rules(h, rules)
        return rules
    if name == POOL_NAME:
        pool2 = load_pool2(protocol_path)
        if pool2 is None:
            raise CorpusChanged("the harvest is of the second pool but the protocol has no [pool2] table")
        if h.get("pool2") != pool2.record():
            raise CorpusChanged("the harvest was made for other publishers or subfields than the protocol's [pool2]")
        seed = pool2.seed
    else:
        label = BATCH_ONLY_POOLS[name]
        table = LATER_POOLS[name](protocol_path)
        if table is None:
            raise CorpusChanged(f"the harvest is of the {label} but the protocol has no [{name}] table")
        if h.get(name) != table.record():
            raise CorpusChanged(f"the harvest of the {label} was made under other rules than the protocol's [{name}]")
        seed = table.seed
    filtered = h.get("filter_licences")
    if (h.get("from_date") != rules.from_date or h.get("work_type") != rules.work_type
            or not isinstance(filtered, list) or not set(rules.licences) <= set(filtered)):
        raise CorpusChanged("the harvest was made under other corpus rules")
    return dataclasses.replace(rules, seed=seed)


def check_first_pool_left_out(candidates, h, pool2, out_dir) -> None:
    """Re-check, at sampling, that no candidate of the second pool is in the first pool's harvest. The first pool's
    folder is the one the harvest recorded; its candidates.jsonl must have the checksum pinned in [pool2]."""
    folder = h.get("first_pool_dir")
    if not isinstance(folder, str) or not folder:
        raise CorpusChanged("the harvest does not record the first pool's folder")
    try:
        ids = first_pool_ids(Path(out_dir) / folder, pool2)
    except HarvestFailed as e:
        raise CorpusChanged(str(e)) from None
    shared = sorted(c.paper_id for c in candidates if c.paper_id in ids)
    if shared:
        raise CorpusChanged(f"{len(shared)} candidates of the second pool are in the first pool's harvest")


def check_earlier_pools_left_out(candidates, h, name, protocol_path, out_dir) -> None:
    """Re-check, at sampling, that no candidate of the third or fourth pool is in an earlier pool. The folders are
    the ones the harvest recorded (relative to this folder); each candidates.jsonl must have the checksum pinned in
    the protocol's table."""
    folders = h.get("earlier_pool_dirs")
    if not isinstance(folders, list) or not folders or not all(isinstance(d, str) and d for d in folders):
        raise CorpusChanged("the harvest does not record the earlier pools' folders")
    table = LATER_POOLS[name](protocol_path)
    dirs = [Path(out_dir) / d for d in folders]
    try:
        if name == "pool4":              # first and second pools are pinned; the third is checked as its own harvest
            if len(dirs) != 3:
                raise HarvestFailed("the harvest does not record three earlier folders")
            ids = earlier_pool_ids(dirs[:2], table.earlier_pools_candidates_sha256)
            third_ids, third_sha = third_pool_ids(dirs[2], protocol_path)
            if third_sha != h.get("third_pool_candidates_sha256"):
                raise HarvestFailed("third pool: candidates.jsonl is not the one the fourth pool's harvest was made with")
            ids = ids | third_ids
        else:
            ids = earlier_pool_ids(dirs, table.earlier_pools_candidates_sha256)
    except HarvestFailed as e:
        raise CorpusChanged(str(e)) from None
    shared = sorted(c.paper_id for c in candidates if c.paper_id in ids)
    if shared:
        raise CorpusChanged(f"{len(shared)} candidates of the {BATCH_ONLY_POOLS[name]} are in an earlier pool's harvest")


def draw_sample(out_dir, protocol_path, record_path, now=_utc_now) -> SampleSummary:
    fp = require_frozen_protocol(protocol_path, record_path)
    rules = load_corpus_rules(protocol_path)
    if load_journals(rules.journals_path).status != "APPROVED":
        raise JournalsNotApproved("the journal list is not approved")
    calibration = load_calibration_list(protocol_path)
    if calibration is not None and calibration.status != "APPROVED":
        raise CalibrationNotApproved("the calibration list is not approved")
    exclude = frozenset(p.paper_id for p in calibration.papers) if calibration is not None else frozenset()
    out = Path(out_dir)
    if (out / "sample.json").exists():
        raise SampleExists("this folder already holds a sample")
    for name in ("harvest.json", "candidates.jsonl"):
        if not (out / name).is_file():
            raise FileNotFoundError(name)
    candidates, h = read_candidates(out)
    rules = pool_rules(protocol_path, rules, h)
    name = batch_only_pool(h)
    if name == POOL_NAME:
        check_first_pool_left_out(candidates, h, load_pool2(protocol_path), out_dir)
    elif name is not None:
        check_earlier_pools_left_out(candidates, h, name, protocol_path, out_dir)
    priority = load_us_priority(protocol_path)
    order, ineligible, screens = sample_plan(candidates, rules, exclude, priority, by_part=name == "pool3")
    us_record = us_counts = None
    if screens is not None:
        us_counts = {k: sum(1 for x in screens.values() if x.cls == k) for k in ("us", "not_us", "unclear")}
        write_jsonl(out / "us_screen.jsonl", [
            {"paper_id": p, "class": screens[p].cls, "us": list(screens[p].us), "other": list(screens[p].other)}
            for p in sorted(screens)])
        us_record = {"us_first": priority.us_first, "terms_version": priority.terms.version,
                     "terms_sha256": priority.terms.sha256, **us_counts,
                     "screen_sha256": hashlib.sha256((out / "us_screen.jsonl").read_bytes()).hexdigest()}
    extra = {}
    if name == "pool3":
        part_of = {c.paper_id: c.part for c in candidates}
        extra = {"parts": {part: sum(1 for p in order if part_of[p] == part) for part in PARTS},
                 "order_rule": "alternate"}
    write_json(out / "sample.json", {
        "seed": rules.seed,
        "sample_size": rules.sample_size,
        "licences": list(rules.licences),
        "versions": list(rules.versions),
        "from_date": rules.from_date,
        "protocol_sha256": fp.sha256,
        "checker": fp.checker,
        "candidates_sha256": h["candidates_sha256"],
        "candidates": len(candidates),
        "eligible": len(order),
        "ineligible": ineligible,
        "calibration_sha256": calibration.sha256 if calibration is not None else None,
        "calibration_papers": len(exclude),
        "us_priority": us_record,
        **extra,
        "order": order,
        "drawn_utc": utc_stamp(now()),
    })
    return SampleSummary(len(candidates), len(order), ineligible, rules.sample_size, us_counts)
