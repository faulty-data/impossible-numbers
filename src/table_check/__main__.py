"""Command line: python3 -m table_check <command>."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

from .batch import InputChanged, RunInProgress, RunMismatch, run_batch
from .evidence import EvidenceMismatch, Ledger, audit_evidence
from .fingerprint import checker_fingerprint
from .corpus.harvest import HarvestExists, HarvestFailed
from .corpus.fetch import OffHoursOnly
from .corpus.run import PdfReaderMissing, SampleMismatch
from .corpus.sample import CorpusChanged, JournalsNotApproved, SampleExists
from .reading.cut import TablesExist
from .protocol import (ProtocolNotFrozen, ProtocolNotPosted, freeze_protocol,
                       record_public_posting)

_REFUSALS = (ProtocolNotFrozen, ProtocolNotPosted, RunInProgress, RunMismatch,
             InputChanged, EvidenceMismatch, HarvestExists, HarvestFailed, SampleExists,
             JournalsNotApproved, SampleMismatch, CorpusChanged, PdfReaderMissing, TablesExist,
             OffHoursOnly)
_NEW = ("cut-tables", "route-tables", "calibration-build", "calibration-rekey", "calibrate-real", "verify",
        "calibrate-verify", "key-results")


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="table_check")
    raw = argparse.RawDescriptionHelpFormatter
    sub = ap.add_subparsers(dest="command", required=True)

    def protocol_args(p, protocol=True):
        if protocol:
            p.add_argument("--protocol", default="protocol/protocol.toml")
        p.add_argument("--record", default="protocol/FROZEN.json")

    r = sub.add_parser("run")
    r.add_argument("pairs_dir")
    r.add_argument("out_dir")
    protocol_args(r)
    r.add_argument("--real-papers", action="store_true")
    f = sub.add_parser("freeze-protocol")
    protocol_args(f)
    p = sub.add_parser("record-posting")
    p.add_argument("url")
    protocol_args(p, protocol=False)
    a = sub.add_parser("audit")
    a.add_argument("out_dir")
    one = sub.add_parser("check", help="check one typed table, or two independent typings of it, and print the result")
    one.add_argument("table", help="a table as JSON (see examples/)")
    one.add_argument("second", nargs="?", help="a second, independent typing of the same table (recommended)")
    one.add_argument("--protocol", help="read the thresholds from this protocol file (default: the built-in ones)")
    one.add_argument("--json", action="store_true", help="print the whole result as JSON")
    sub.add_parser("fingerprint")
    y = sub.add_parser("synth")
    y.add_argument("out_dir")
    y.add_argument("--seed", type=int, default=7)
    y.add_argument("--n", type=int, default=200)
    y.add_argument("--honest", type=int, default=0)
    y.add_argument("--instructions", type=int, default=0)
    y.add_argument("--medical", type=int, default=0)
    y.add_argument("--no-render", action="store_true")
    c = sub.add_parser("calibrate")
    c.add_argument("truth_dir")
    c.add_argument("transcripts_dir", nargs="?")
    c.add_argument("--perfect", action="store_true")
    c.add_argument("--json", default=None)
    c.add_argument("--protocol", default="protocol/protocol.toml")
    t = sub.add_parser("transcribe")
    t.add_argument("synth_dir")
    t.add_argument("out_dir")
    t.add_argument("--budget", required=True)
    t.add_argument("--past-pause", action="store_true")
    t.add_argument("--dry-run", action="store_true")
    t.add_argument("--tables", action="store_true")
    t.add_argument("--batch", action="store_true")
    t.add_argument("--poll-seconds", type=int, default=60)
    protocol_args(t)
    k = sub.add_parser("check-key")
    k.add_argument("--call", action="store_true")
    k.add_argument("--protocol", default="protocol/protocol.toml")
    h = sub.add_parser("corpus-harvest")
    h.add_argument("out_dir")
    h.add_argument("--protocol", default="protocol/protocol.toml")
    h2 = sub.add_parser("corpus-harvest-pool2", help="harvest the second pool (amendment 1.2) by publisher and subfield")
    h2.add_argument("out_dir")
    h2.add_argument("--first-pool", required=True, help="the first pool's corpus folder, whose candidates are left out")
    h2.add_argument("--protocol", default="protocol/protocol.toml")
    for n, what in (("3", "third pool (amendment 1.3 draft) by subject phrases"),
                    ("4", "fourth pool (amendment 1.3 draft) by subfield and author country")):
        hp = sub.add_parser(f"corpus-harvest-pool{n}", help=f"harvest the {what}")
        hp.add_argument("out_dir")
        hp.add_argument("--earlier-pool", action="append", required=True, dest="earlier_pools",
                        help="an earlier pool's corpus folder, whose candidates are left out; give every earlier pool, in the protocol's order")
        hp.add_argument("--protocol", default="protocol/protocol.toml")
    cs = sub.add_parser("corpus-sample")
    cs.add_argument("out_dir")
    protocol_args(cs)
    cd = sub.add_parser("corpus-download")
    cd.add_argument("out_dir")
    cd.add_argument("--max-downloads", type=int, required=True)
    protocol_args(cd)
    cbt = sub.add_parser("corpus-batch", help="draw a further batch after the pilot and earlier batches",
                         formatter_class=raw, epilog="Exit codes: 0 done; 2 refused; 4 request limit reached; "
                         "6 the order ran out before the batch was full.")
    cbt.add_argument("corpus_dir")
    cbt.add_argument("batch_dir")
    cbt.add_argument("--after", action="append", default=[], help="the pilot's folder and every earlier batch, in order")
    cbt.add_argument("--max-downloads", type=int, required=True)
    protocol_args(cbt)
    chl = sub.add_parser("corpus-hand-list", help="write the page of papers to download by hand",
                         formatter_class=raw, epilog="Exit codes: 0 done; 2 refused.")
    chl.add_argument("corpus_dir")
    chl.add_argument("--protocol", default="protocol/protocol.toml")
    ci = sub.add_parser("corpus-import", help="file the PDFs saved by hand as the download would",
                        formatter_class=raw,
                        epilog="Exit codes: 0 every PDF filed; 2 refused before reading files; "
                               "5 some files were refused (the rest are filed).")
    ci.add_argument("corpus_dir")
    ci.add_argument("folder")
    protocol_args(ci)
    cv = sub.add_parser("corpus-verify")
    cv.add_argument("out_dir")
    ct = sub.add_parser("cut-tables", help="cut the tables of every accepted paper of a corpus folder", formatter_class=raw,
                         epilog="Exit codes: 0 done; 2 refused; 5 some papers could not be read (the rest are cut).")
    ct.add_argument("corpus_dir")
    ct.add_argument("tables_dir")
    ct.add_argument("--protocol", default="protocol/protocol.toml")
    rt = sub.add_parser("route-tables", help="have the router label each cut table (calls a model)", formatter_class=raw,
                         epilog="Exit codes: 0 done; 2 refused (or no key); 3 budget stop; 4 pause at 80%; 5 error.")
    rt.add_argument("tables_dir")
    rt.add_argument("--budget", required=True)
    rt.add_argument("--past-pause", action="store_true")
    rt.add_argument("--dry-run", action="store_true")
    protocol_args(rt)
    cb = sub.add_parser("calibration-build", help="build a calibration folder from a harvest; "
                        "a smaller --papers on a rerun shrinks the draft", formatter_class=raw,
                        epilog="Exit codes: 0 done; 2 refused; 4 request limit reached (limit or list_limit); "
                        "5 list pages could not be used (list_errors); 6 candidates exhausted.")
    cb.add_argument("harvest_dir")
    cb.add_argument("out_dir")
    cb.add_argument("--papers", type=int, required=True,
                    help="papers to accept; a smaller --papers on a rerun shrinks the draft")
    cb.add_argument("--max-list-requests", type=int, required=True)
    cb.add_argument("--max-requests", type=int, required=True)
    cb.add_argument("--protocol", default="protocol/protocol.toml")
    ck = sub.add_parser("calibration-rekey", help="rebuild the answer keys of the papers this folder accepted, from the "
                        "records it stored, with no requests", formatter_class=raw,
                        epilog="Exit codes: 0 done; 2 refused (the folder is left as it was).")
    ck.add_argument("cal_dir")
    cr = sub.add_parser("calibrate-real", help="score transcriptions of real tables against their answer keys", formatter_class=raw,
                         epilog="Exit codes: 0 done; 2 refused (no answer keys, or the protocol is not posted).")
    cr.add_argument("cal_dir")
    cr.add_argument("tables_dir")
    cr.add_argument("transcripts_dir")
    cr.add_argument("--json", default=None)
    protocol_args(cr)
    kr = sub.add_parser("key-results", help="sort a run's verified flags by whether the abstract or the conclusions "
                        "name their result (amendment 1.4; reads the corpus, calls no model)", formatter_class=raw,
                        epilog="Exit codes: 0 done; 2 refused (no verified cards).")
    kr.add_argument("run_dir")
    kr.add_argument("corpus_dir")
    v = sub.add_parser("verify", help="take each flag of a run folder through the checks and assign its tier "
                       "(reads Crossref, calls models)", formatter_class=raw,
                       epilog="Exit codes: 0 done; 2 refused; 3 budget stop; 4 pause at 80%; 5 error.")
    v.add_argument("run_dir")
    v.add_argument("corpus_dir")
    v.add_argument("tables_dir")
    v.add_argument("--budget", required=True)
    v.add_argument("--past-pause", action="store_true")
    v.add_argument("--dry-run", action="store_true")
    protocol_args(v)
    cv2 = sub.add_parser("calibrate-verify", help="measure the blind re-read and the innocent read on a synthetic "
                         "set (calls models; reads only the synthetic set)", formatter_class=raw,
                         epilog="Exit codes: 0 done; 2 refused; 3 budget stop; 4 pause at 80%; 5 error.")
    cv2.add_argument("synth_dir")
    cv2.add_argument("out_dir")
    cv2.add_argument("--budget", required=True)
    cv2.add_argument("--past-pause", action="store_true")
    cv2.add_argument("--dry-run", action="store_true")
    cv2.add_argument("--json", default=None)
    cv2.add_argument("--protocol", default="protocol/protocol.toml")
    return ap


def _corpus_harvest(args) -> int:
    from .corpus import fetch as corpus_fetch
    from .corpus.harvest import harvest

    s = harvest(Path(args.protocol), Path(args.out_dir), corpus_fetch.make_fetcher())
    print(f"journals: {s.journals}\nrequests: {s.requests}\ncandidates: {s.candidates}\nunparsed: {s.unparsed}")
    return 0


def _corpus_harvest_pool2(args) -> int:
    from .corpus import fetch as corpus_fetch
    from .corpus.pool2 import harvest_pool2

    s = harvest_pool2(Path(args.protocol), Path(args.out_dir), Path(args.first_pool), corpus_fetch.make_fetcher())
    print(f"pairs: {s.pairs}\nrequests: {s.requests}\ncandidates: {s.candidates}\nunparsed: {s.unparsed}\n"
          f"left out (first pool): {s.left_out_first_pool}\nduplicates: {s.duplicates}")
    return 0


def _corpus_harvest_later_pool(args, harvest) -> int:
    from .corpus import fetch as corpus_fetch

    s = harvest(Path(args.protocol), Path(args.out_dir), [Path(d) for d in args.earlier_pools], corpus_fetch.make_fetcher())
    lines = [f"queries: {s.queries}", f"requests: {s.requests}", f"candidates: {s.candidates}", f"unparsed: {s.unparsed}",
             f"left out (earlier pools): {s.left_out_earlier_pools}", f"duplicates: {s.duplicates}"]
    if args.command == "corpus-harvest-pool3":
        lines.append(f"dropped (no exact phrase): {s.dropped_no_exact_phrase}")
        lines.append(f"dropped (abstract unreadable): {s.dropped_abstract_unreadable}")
    print("\n".join(lines))
    return 0


def _corpus_harvest_pool3(args) -> int:
    from .corpus.pools34 import harvest_pool3

    return _corpus_harvest_later_pool(args, harvest_pool3)


def _corpus_harvest_pool4(args) -> int:
    from .corpus.pools34 import harvest_pool4

    return _corpus_harvest_later_pool(args, harvest_pool4)


def _corpus_sample(args) -> int:
    from .corpus.sample import draw_sample

    s = draw_sample(Path(args.out_dir), Path(args.protocol), Path(args.record))
    lines = [f"candidates: {s.candidates}", f"eligible: {s.eligible}"]
    lines += [f"ineligible {k}: {v}" for k, v in sorted(s.ineligible.items())]
    lines.append(f"sample size: {s.sample_size}")
    if s.us_counts is not None:
        lines += [f"us: {s.us_counts['us']}", f"not us: {s.us_counts['not_us']}", f"unclear: {s.us_counts['unclear']}"]
    print("\n".join(lines))
    return 0


def _corpus_download(args) -> int:
    from .corpus import fetch as corpus_fetch
    from .corpus.run import download_sample

    if args.max_downloads < 1:
        print("--max-downloads must be at least 1", file=sys.stderr)
        return 2
    s = download_sample(Path(args.out_dir), Path(args.protocol), Path(args.record),
                        corpus_fetch.make_fetcher(), args.max_downloads)
    lines = [f"considered: {s.considered}", f"accepted: {s.accepted} of {s.sample_size}",
             f"requests: {s.requests}"]
    lines += [f"outcome {k}: {v}" for k, v in sorted(s.by_outcome.items())]
    for label, n in (("hand accepted", s.hand_accepted), ("hand pending", s.hand_pending),
                     ("hand not requested", s.hand_not_requested)):
        if n:
            lines.append(f"{label}: {n}")
    lines += [f"host refused {h}: {n}" for h, n in sorted(s.host_refused.items())]
    if s.stopped:
        lines.append(f"stopped: {s.stopped}")
    print("\n".join(lines))
    return {None: 0, "limit": 4, "exhausted": 6}[s.stopped]


def _corpus_batch(args) -> int:
    from .corpus import fetch as corpus_fetch
    from .corpus.nextbatch import draw_batch
    from .corpus.rules import load_corpus_rules
    from .protocol import require_posted_protocol

    if args.max_downloads < 1:
        print("--max-downloads must be at least 1", file=sys.stderr)
        return 2
    require_posted_protocol(Path(args.protocol), Path(args.record))
    size = load_corpus_rules(Path(args.protocol)).sample_size      # every batch is as large as the protocol's sample
    s = draw_batch(Path(args.corpus_dir), Path(args.batch_dir), [Path(a) for a in args.after], size,
                   Path(args.protocol), Path(args.record), corpus_fetch.make_fetcher(), args.max_downloads)
    lines = [f"considered: {s.considered}", f"accepted: {s.accepted} of {s.batch_size}", f"requests: {s.requests}"]
    lines += [f"outcome {k}: {v}" for k, v in sorted(s.by_outcome.items())]
    if s.first_rank is not None:
        lines += [f"first rank: {s.first_rank}", f"last rank: {s.last_rank}"]
    for kind, hosts in s.passed_over_by_host.items():
        lines += [f"passed over ({kind}) {h}: {n}" for h, n in sorted(hosts.items())]
    if s.stopped:
        lines.append(f"stopped: {s.stopped}")
    print("\n".join(lines))
    return {None: 0, "limit": 4, "exhausted": 6}[s.stopped]


def _corpus_hand_list(args) -> int:
    from .corpus.handlist import make_hand_list

    s = make_hand_list(Path(args.corpus_dir), Path(args.protocol))
    lines = [f"hand slots: {s.slots}"] + [f"  {h}: {n}" for h, n in s.by_host.items()]
    lines.append(f"Open {Path(args.corpus_dir) / 'hand-list.html'} in a browser and save each paper's PDF "
                 "into one new, empty folder.")
    print("\n".join(lines))
    return 0


def _corpus_import(args) -> int:
    from .corpus.handlist import import_hand

    s = import_hand(Path(args.corpus_dir), Path(args.folder), Path(args.protocol), Path(args.record),
                    report=lambda line: print(line, flush=True))
    print("\n".join(s.tail))
    return 5 if s.refused else 0


def _corpus_verify(args) -> int:
    from .corpus.run import verify_corpus

    problems, papers, pages = verify_corpus(Path(args.out_dir))
    if problems:
        print("\n".join(problems))
        return 1
    print(f"corpus intact: {papers} papers, {pages} pages")
    return 0


def _run(args) -> int:
    s = run_batch(Path(args.pairs_dir), Path(args.out_dir), Path(args.protocol),
                  Path(args.record), require_posted=args.real_papers)
    lines = [f"tables: {s.tables}", f"flags: {s.flags}", f"held_flags: {s.held_flags}",
             f"set_aside_flags: {s.set_aside_flags}", f"tested: {s.tested}",
             f"cells: {s.cells_agreed} of {s.cells_total} agreed",
             f"tables whose two readings stated the notes differently (checked under both): {s.notes_split}",
             f"tables with a flag under one reading's notes only: {s.split_flag_tables}",
             f"resumed: {s.resumed}"]
    lines += [f"status {k}: {v}" for k, v in sorted(s.by_status.items())]
    lines += [f"skipped {k}: {v}" for k, v in sorted(s.skipped_reasons.items())]
    lines += [f"unreadable {k}: {v}" for k, v in sorted(s.unreadable.items())]
    print("\n".join(lines))
    return 0


def _audit(args) -> int:
    out = Path(args.out_dir)
    ledger = Ledger(out / "ledger.sqlite")
    problems = audit_evidence(out / "evidence", ledger)
    if problems:
        print("\n".join(problems))
        return 1
    print(f"evidence intact: {len(ledger.bundles())} bundles")
    return 0


def _synth(args) -> int:
    from .synth.generate import generate_suite, write_suite
    from .synth.honest import generate_honest
    from .synth.instructions import generate_instruction_pages
    from .synth.render import render_files, renderer_problem

    suite = generate_suite(args.seed, args.n)
    if args.honest:
        suite += generate_honest(args.seed, args.honest)
    if args.instructions:
        suite += generate_instruction_pages(args.seed, args.instructions)
    if args.medical:
        from .synth.medical import generate_medical
        suite += generate_medical(args.seed, args.medical)
    out = Path(args.out_dir)
    write_suite(suite, out)
    if not args.no_render:
        problem = renderer_problem()
        if problem:
            print(problem, file=sys.stderr)
            return 2
        for st in suite:
            render_files(st, out)
    print(f"wrote {len(suite)} tables")
    return 0


def _calibrate(args) -> int:
    import hashlib

    from .calibrate import calibrate, report_dict, report_text
    from .params import load_params

    if args.perfect == (args.transcripts_dir is not None):
        print("give exactly one of TRANSCRIPTS_DIR and --perfect", file=sys.stderr)
        return 2
    truth = Path(args.truth_dir)
    protocol = Path(args.protocol)
    if not truth.is_dir():
        print(f"truth folder not found: {truth}", file=sys.stderr)
        return 2
    if not protocol.is_file():
        print(f"protocol file not found: {protocol}", file=sys.stderr)
        return 2
    tx = None if args.perfect else Path(args.transcripts_dir)
    if tx is not None and not tx.is_dir():
        print(f"transcriptions folder not found: {tx}", file=sys.stderr)
        return 2
    try:
        report = calibrate(truth, tx, load_params(protocol))
    except ValueError as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(report_text(report))
    if args.json:
        d = report_dict(report)
        d["protocol_sha256"] = hashlib.sha256(protocol.read_bytes()).hexdigest()
        d["checker"] = checker_fingerprint()
        Path(args.json).write_text(
            json.dumps(d, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return 0 if report.gate1_pass else 1


def _is_posted(protocol, record) -> bool:
    from .protocol import ProtocolNotFrozen, ProtocolNotPosted, require_posted_protocol
    try:
        require_posted_protocol(protocol, record)
    except (ProtocolNotFrozen, ProtocolNotPosted):
        return False
    return True


def _transcribe(args) -> int:
    from .llm.budget import Budget, parse_dollars
    from .llm.client import make_batch_client, make_client
    from .llm.models import load_models
    from .llm.prices import format_dollars
    from .protocol import require_posted_protocol
    from .reading.pages import list_cut_tables, list_pages
    from .reading.transcribe import transcribe, transcribe_tables

    if args.poll_seconds < 0:
        print("--poll-seconds cannot be negative", file=sys.stderr)
        return 2
    make = (lambda: make_batch_client(args.poll_seconds)) if args.batch else make_client

    limit = parse_dollars(args.budget)
    synth, protocol = Path(args.synth_dir), Path(args.protocol)
    out = Path(args.out_dir)
    if args.tables:
        from .reading.context import load_reading
        from .corpus.calibration import withdrawn_among
        stems = {p.stem for p in (synth / "regions").glob("*.json")}
        withdrawn = withdrawn_among(stems, protocol)
        found = list_cut_tables(synth, load_reading(protocol).context_max_chars, skip_papers=withdrawn)
        if not found:
            print(f"not read: cut failed {found.not_cut}, routed out {found.routed_out}, "
                  f"not yet routed {found.not_routed}")
            if withdrawn:
                print(f"left out (withdrawn): {len(withdrawn)}")
            print("no tables found", file=sys.stderr)
            return 2
        from .corpus import write_json
        from .corpus.calibration import CalibrationChanged, require_calibration_or_posted
        ids = {p.paper_id for p in found}
        cal = require_calibration_or_posted(ids, protocol, Path(args.record))
        pin = None
        if cal is not None:
            listed = sorted(ids & {p.paper_id for p in cal.papers})
            if listed:
                pin = {"calibration_sha256": cal.sha256, "paper_ids": listed}
        draft = None if cal is None else {p.paper_id for p in cal.papers if not p.withdrawn}
        if draft is not None:
            posted = _is_posted(protocol, Path(args.record))
            allowed = None if posted else frozenset(draft)
        else:
            allowed = None
        pin_path = out / "calibration.json"
        if pin is not None and not args.dry_run:
            if pin_path.is_file():
                if json.loads(pin_path.read_text(encoding="utf-8")) != pin:
                    raise CalibrationChanged("this folder was read under another calibration list")
        models = load_models(protocol)
        client = None if args.dry_run else make()
        if pin is not None and not args.dry_run and not pin_path.is_file():
            write_json(pin_path, pin)
        s = transcribe_tables(synth, out, client, models, Budget(limit, args.past_pause), dry_run=args.dry_run,
                              items=found, allowed_papers=allowed, batch=args.batch)
    else:
        found = list_pages(synth)
        if not found:
            print("no pages found", file=sys.stderr)
            return 2
        if any(p.paper_id not in ("synthetic", "synthetic-honest") for p in found):
            require_posted_protocol(protocol, Path(args.record))
        models = load_models(protocol)
        client = None if args.dry_run else make()
        s = transcribe(synth, out, client, models, Budget(limit, args.past_pause), dry_run=args.dry_run,
                       batch=args.batch)
    lines = [f"tables: {s.tables}", f"calls: {s.calls}",
             f"written: a {s.written['a']}, b {s.written['b']}",
             f"unreadable: a {s.unreadable['a']}, b {s.unreadable['b']}",
             f"skipped (already done): {s.skipped_existing}", f"spent: {format_dollars(s.spent_nano)}"]
    if args.tables:
        lines.append(f"not read: cut failed {found.not_cut}, routed out {found.routed_out}, "
                     f"not yet routed {found.not_routed}")
        if withdrawn:
            lines.append(f"left out (withdrawn): {len(withdrawn)}")
    if args.dry_run:
        covers = "yes" if s.spent_nano + s.worst_case_nano <= limit else "no"
        lines += [f"calls planned: {s.planned_calls}", f"worst case: {format_dollars(s.worst_case_nano)}",
                  f"budget covers the worst case: {covers}"]
    if s.batch_ids:
        lines.append("batches: " + ", ".join(s.batch_ids))
    if s.uncollected_batches:
        lines.append(f"uncollected batches: {s.uncollected_batches}")
        if args.dry_run and not args.batch:
            lines.append("a real run without --batch will refuse: run with --batch to collect them first")
    if s.stopped:
        lines.append(f"stopped: {s.stopped}" + (f": {s.error}" if s.error else ""))
    print("\n".join(lines))
    return {None: 0, "budget": 3, "pause": 4, "error": 5}[s.stopped]


def _cut_tables(args) -> int:
    from .reading.context import load_reading
    from .reading.cut import cut_corpus

    papers, tables, not_cut, unread = cut_corpus(Path(args.corpus_dir), Path(args.tables_dir),
                                                 load_reading(Path(args.protocol)).context_max_chars)
    lines = [f"papers: {papers}", f"tables found: {tables}", f"not cut: {not_cut}"]
    if unread:
        lines.append(f"papers not read: {len(unread)}")
    print("\n".join(lines))
    return 5 if unread else 0


def _route_tables(args) -> int:
    import os

    from .corpus.calibration import require_calibration_or_posted, withdrawn_among
    from .llm.budget import Budget, parse_dollars
    from .llm.client import make_client
    from .llm.models import load_router
    from .llm.prices import format_dollars
    from .reading.route import ROUTE_KINDS, route_tables

    limit = parse_dollars(args.budget)
    tables_dir, protocol = Path(args.tables_dir), Path(args.protocol)
    ids = {p.stem for p in (tables_dir / "regions").glob("*.json")}
    withdrawn = withdrawn_among(ids, protocol)
    ids -= withdrawn
    if not ids:
        if withdrawn:
            print(f"left out (withdrawn): {len(withdrawn)}")
        print("no cut tables found", file=sys.stderr)
        return 2
    require_calibration_or_posted(ids, protocol, Path(args.record))
    router = load_router(protocol)
    if not args.dry_run and "ANTHROPIC_API_KEY" not in os.environ:
        print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    client = None if args.dry_run else make_client()
    s = route_tables(tables_dir, client, router, Budget(limit, args.past_pause), dry_run=args.dry_run,
                     skip_papers=withdrawn)
    lines = [f"tables: {s.tables}", f"calls: {s.calls}"]
    lines += [f"kind {k}: {s.kinds[k]}" for k in ROUTE_KINDS]
    lines += [f"unreadable: {s.unreadable}", f"no text layer (forwarded unrouted): {s.no_text_layer}",
              f"not cut: {s.not_cut}", f"skipped (already routed): {s.skipped_existing}",
              f"spent: {format_dollars(s.spent_nano)}"]
    if withdrawn:
        lines.append(f"left out (withdrawn): {len(withdrawn)}")
    if args.dry_run:
        covers = "yes" if s.spent_nano + s.worst_case_nano <= limit else "no"
        lines += [f"tables planned: {s.planned_tables}", f"worst case: {format_dollars(s.worst_case_nano)}",
                  f"budget covers the worst case: {covers}"]
    if s.stopped:
        lines.append(f"stopped: {s.stopped}" + (f": {s.error}" if s.error else ""))
    print("\n".join(lines))
    return {None: 0, "budget": 3, "pause": 4, "error": 5}[s.stopped]


def _calibration_build(args) -> int:
    from .calib.build import build_calibration
    from .corpus import fetch as corpus_fetch

    s = build_calibration(Path(args.harvest_dir), Path(args.protocol), corpus_fetch.make_fetcher(),
                          Path(args.out_dir), args.papers, args.max_list_requests, args.max_requests)
    lines = [f"papers PubMed Central holds: {s.pmc_papers}", f"pmcid present but not parsed: {s.pmcid_unparsed}",
             f"already on the list: {s.carried}", f"eligible: {s.eligible}", f"keys tried: {s.keys_tried}",
             f"keys usable: {s.keys_ok}", f"PDFs tried: {s.pdfs_tried}", f"accepted: {s.accepted} of {args.papers}",
             f"answer-key tables: {s.key_tables}", f"list requests: {s.list_requests}", f"requests: {s.requests}"]
    lines += [f"key tables left out ({reason}): {n}" for reason, n in sorted(s.key_losses.items())]
    lines += [f"error: {e}" for e in s.errors]
    if s.stopped:
        lines.append(f"stopped: {s.stopped}")
    print("\n".join(lines))
    return {None: 0, "limit": 4, "list_limit": 4, "list_errors": 5, "exhausted": 6}[s.stopped]


def _calibration_rekey(args) -> int:
    from .calib.build import rekey_calibration

    s = rekey_calibration(Path(args.cal_dir))
    lines = [f"papers: {s.papers}", f"answer-key tables: {s.key_tables}"]
    lines += [f"{name}: {', '.join(ids) if ids else 'none'}"
              for name, ids in (("changed", s.changed), ("added", s.added), ("removed", s.removed))]
    lines += [f"key tables left out ({reason}): {n}" for reason, n in sorted(s.key_losses.items())]
    print("\n".join(lines))
    return 0


def _calibrate_real(args) -> int:
    from .calib.score import real_report_dict, real_report_text, score_real
    from .corpus import write_json
    from .corpus.calibration import require_calibration_or_posted, withdrawn_among
    from .params import load_params

    cal, tables, transcripts = Path(args.cal_dir), Path(args.tables_dir), Path(args.transcripts_dir)
    ids = {p.stem.split(".T", 1)[0] for p in (cal / "keys").glob("*.json") if not p.name.endswith(".notes.json")}
    withdrawn = withdrawn_among(ids, Path(args.protocol))
    ids -= withdrawn
    if withdrawn:
        print(f"left out (withdrawn): {len(withdrawn)}")
    if not ids:
        print("no answer keys found", file=sys.stderr)
        return 2
    require_calibration_or_posted(ids, Path(args.protocol), Path(args.record))
    report = score_real(cal, tables, transcripts, load_params(Path(args.protocol)), skip_papers=withdrawn)
    print(real_report_text(report))
    if args.json:
        write_json(Path(args.json), real_report_dict(report))
    return 0



def _key_results(args) -> int:
    from .corpus import write_json
    from .verify.conclusions import sort_run

    run = Path(args.run_dir)
    if not any((run / "verified").glob("*.json")):
        print("no verified cards in this run folder", file=sys.stderr)
        return 2
    out = sort_run(run, Path(args.corpus_dir))
    write_json(run / "key_results.json", out)
    c = out["counts"]
    print(f"key {c['key']}, unknown {c['unknown']}, not key {c['not_key']}: written to key_results.json")
    return 0

def _verify(args) -> int:
    from datetime import datetime, timezone

    from .corpus import fetch as corpus_fetch
    from .llm import client as llm_client
    from .llm.budget import Budget, parse_dollars
    from .llm.models import load_verify_models
    from .llm.prices import format_dollars
    from .protocol import require_posted_protocol
    from .params import load_params
    from .verify.run import VerifyStopped, verify_run

    limit = parse_dollars(args.budget)
    protocol_path = Path(args.protocol)
    protocol = require_posted_protocol(protocol_path, Path(args.record))
    models = load_verify_models(protocol_path)
    client = None if args.dry_run else llm_client.make_client()
    fetcher = None if args.dry_run else corpus_fetch.make_fetcher()
    stopped = None
    try:
        s = verify_run(Path(args.run_dir), Path(args.corpus_dir), Path(args.tables_dir), client, fetcher, models,
                       Budget(limit, args.past_pause), lambda: datetime.now(timezone.utc), dry_run=args.dry_run,
                       protocol=protocol, params=load_params(protocol_path))
    except VerifyStopped as e:
        s, stopped = e.summary, e
    lines = [f"flags: {s.flags}", f"verified before: {s.verified_before}", f"calls: {s.calls}",
             f"spent: {format_dollars(s.spent_nano)}"]
    lines += [f"tier {k}: {v}" for k, v in sorted(s.tiers.items())]
    lines += [f"stopped at {k}: {v}" for k, v in sorted(s.stopped_by.items())]
    lines += [f"unreadable {k}: {v}" for k, v in sorted(s.unreadable.items())]
    lines += [f"held tables {k}: {v}" for k, v in sorted(s.held_tables_reread.items())]
    if s.held_tables_pending:     # no re-read record yet (a dry run, a stop, or no crop on disk)
        lines.append(f"held tables awaiting the table re-read: {len(s.held_tables_pending)}")
    if args.dry_run:      # an upper bound: every correction lookup assumed to pass
        covers = "yes" if s.spent_nano + s.worst_case_nano <= limit else "no"
        lines += [f"calls planned: {s.planned_calls}", f"worst case: {format_dollars(s.worst_case_nano)}",
                  f"budget covers the worst case: {covers}"]
    if stopped is not None:
        lines.append(f"stopped: {stopped.why}: {stopped}")
    print("\n".join(lines))
    return 0 if stopped is None else {"budget": 3, "pause": 4, "error": 5}[stopped.why]


def _calibrate_verify(args) -> int:
    from .corpus import write_json
    from .llm import client as llm_client
    from .llm.budget import Budget, parse_dollars
    from .llm.models import load_verify_models
    from .llm.prices import format_dollars
    from .params import load_params
    from .verify.calibrate import calibrate_verify, report_dict, report_text

    limit = parse_dollars(args.budget)
    synth, protocol = Path(args.synth_dir), Path(args.protocol)
    if not any((synth / "truth").glob("*.json")):
        print(f"no truth tables found in {synth / 'truth'}", file=sys.stderr)
        return 2
    models, params = load_verify_models(protocol), load_params(protocol)
    client = None if args.dry_run else llm_client.make_client()
    r = calibrate_verify(synth, Path(args.out_dir), client, models, Budget(limit, args.past_pause),
                         dry_run=args.dry_run, params=params)
    lines = [report_text(r)]
    if args.dry_run:
        covers = "yes" if r.spent_nano + r.worst_case_nano <= limit else "no"
        lines.append(f"budget covers the worst case: {covers}")
    print("\n".join(lines))
    if args.json:
        write_json(Path(args.json), report_dict(r))
    return {None: 0, "budget": 3, "pause": 4, "error": 5}[r.stopped]


def _check_key(args) -> int:
    import os

    if "ANTHROPIC_API_KEY" not in os.environ:
        print("ANTHROPIC_API_KEY is not set")
        return 1
    if not args.call:
        print("ANTHROPIC_API_KEY is set")
        return 0
    from .llm import client as llm_client
    from .llm.models import load_models

    try:
        models = load_models(args.protocol)
    except FileNotFoundError:
        print(f"protocol file not found: {args.protocol}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"protocol refused: {type(e).__name__}: {' '.join(str(e).split())}", file=sys.stderr)
        return 2
    try:
        llm_client.make_client().ping(models.reader_image, models.thinking)
    except Exception as e:
        status = getattr(e, "status_code", None)
        tail = f" (HTTP {status})" if isinstance(status, int) and not isinstance(status, bool) else ""
        print(f"key check failed: {type(e).__name__}{tail}")
        return 1
    print("key works")
    return 0


def _check_one(args) -> int:
    """One typed table through the gate, the coherence test and the checks. No protocol record is needed:
    the command reads what it is given and writes nothing."""
    from .model import InvalidTable, load_table
    from .params import Params, load_params
    from .runner import outcome_to_dict, run_table
    try:
        a = load_table(Path(args.table))
        b = load_table(Path(args.second)) if args.second else a
        params = load_params(Path(args.protocol)) if args.protocol else Params()
    except json.JSONDecodeError as e:
        print(f"not valid JSON: {e}", file=sys.stderr)
        return 2
    except (InvalidTable, OSError, ValueError) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    o = run_table(a, b, params)
    if args.json:
        print(json.dumps(outcome_to_dict(o), indent=1, ensure_ascii=False))
        return 0
    print(f"table {o.paper_id} {o.table_id}: {o.status}")
    if not args.second:
        print("typed once: a second, independent typing would catch a typing slip")
    print(f"relations tested: {o.tested}")
    for reason, n in sorted(o.skipped.items()):
        print(f"skipped ({reason}): {n}")
    for line in o.problems:
        print(f"problem: {line}")
        if "did not agree" in line:
            print("  the two files must use the same row labels, column labels and roles for the same cells; "
                  "compare them side by side")
    for title, flags in (("FLAG", o.flags), ("held (many failures in one table usually mean a misreading)", o.held_flags),
                         ("set aside (the paper claims less than its numbers support)", o.set_aside_flags)):
        for f in flags:
            cells = "; ".join(f"{k.row} / {k.col} / {getattr(k.role, 'value', k.role)}" for k in f.cells)
            print(f"{title}: {getattr(f.check, 'value', f.check)} at {cells}")
            print(f"  {f.arithmetic}")
            print(f"  {f.trace}")
            for name in f.loosened:
                print(f"  rests on the loosened reading: {name}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        if args.command == "run":
            return _run(args)
        if args.command == "freeze-protocol":
            rec = freeze_protocol(Path(args.protocol), Path(args.record), date.today())
            print(json.dumps(asdict(rec), sort_keys=True, indent=2))
            return 0
        if args.command == "record-posting":
            rec = record_public_posting(Path(args.record), args.url, date.today())
            print(json.dumps(asdict(rec), sort_keys=True, indent=2))
            return 0
        if args.command == "audit":
            return _audit(args)
        if args.command == "check":
            return _check_one(args)
        if args.command == "synth":
            return _synth(args)
        if args.command == "calibrate":
            return _calibrate(args)
        if args.command == "check-key":
            return _check_key(args)
        if args.command == "transcribe":
            return _transcribe(args)
        if args.command in _NEW:
            return {"cut-tables": _cut_tables, "route-tables": _route_tables,
                    "calibration-build": _calibration_build, "calibration-rekey": _calibration_rekey,
                    "calibrate-real": _calibrate_real, "verify": _verify, "key-results": _key_results,
                    "calibrate-verify": _calibrate_verify}[args.command](args)
        if args.command.startswith("corpus-"):
            return {"corpus-harvest": _corpus_harvest, "corpus-harvest-pool2": _corpus_harvest_pool2,
                    "corpus-harvest-pool3": _corpus_harvest_pool3, "corpus-harvest-pool4": _corpus_harvest_pool4, "corpus-sample": _corpus_sample,
                    "corpus-download": _corpus_download, "corpus-verify": _corpus_verify,
                    "corpus-batch": _corpus_batch, "corpus-hand-list": _corpus_hand_list, "corpus-import": _corpus_import}[args.command](args)
        print(checker_fingerprint())
        return 0
    except _REFUSALS as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        if args.command in ("run", "transcribe") or args.command in _NEW or args.command.startswith("corpus-"):
            print(f"{type(e).__name__}: {e}", file=sys.stderr)
            return 2
        raise
    except OSError as e:
        if args.command.startswith("corpus-") or args.command in _NEW:
            print(f"{type(e).__name__}: {e}", file=sys.stderr)
            return 2
        raise
    except ValueError as e:
        if (args.command in ("freeze-protocol", "record-posting", "transcribe") or args.command in _NEW
                or args.command.startswith("corpus-")):
            print(f"{type(e).__name__}: {e}", file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":
    raise SystemExit(main())
