"""The Claim Check command.

    python -m claim_check calibrate        measure Part A on made-up sentences; exit 0 when every gate holds
    python -m claim_check link-calibrate --dry-run
                                           Part B: the number of calls and their worst-case cost; no call is made
    python -m claim_check link-calibrate --budget <dollars> --out <folder>
                                           measure Part B on made-up papers with paid model calls
                                           (--papers-per-kind N for a smaller set, in a folder of its own;
                                           --seed N for papers the rule has not been fitted to)
    python -m claim_check link-calibrate --rescore <folder of a run> --out <folder>
                                           score the kept replies of a run again; no call, no client package
    python -m claim_check link-paper --xml <path> --source registered|screening --budget <dollars> --out <folder>
                                          (refused unless the code and protocol/claim_check.toml equal the
                                           [claim_check] table of protocol/protocol.toml)
                                           Part B on one paper already raised elsewhere; --dry-run calls nothing.
                                           The folder quotes the paper: keep it private

Exit codes of link-calibrate and link-paper: 0 every gate holds, or the paper was read; 1 a gate failed; 2 refused;
3 budget stop; 4 pause at 80%; 5 error.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .calibrate import HELD, HONEST, KEYS, PLANTED, SEEDS, failures, gates, measure
from .settings import DEFAULT_PROTOCOL, load_settings
from .synth import make_items


def _count(text: str) -> int:
    n = int(text)
    if n < 1:
        raise ValueError
    return n


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m claim_check")
    sub = parser.add_subparsers(dest="command")
    c = sub.add_parser("calibrate", help="measure Part A on made-up sentences; exit 0 when every gate holds")
    c.add_argument("--honest", type=int, default=HONEST)
    c.add_argument("--held", type=int, default=HELD)
    c.add_argument("--planted", type=int, default=PLANTED)
    c.add_argument("--protocol", default=str(DEFAULT_PROTOCOL))
    c.add_argument("--show", type=int, default=5, help="how many wrongly read sentences to print for each seed")
    b = sub.add_parser("link-calibrate", help="measure Part B on made-up papers (paid model calls)")
    b.add_argument("--papers-per-kind", type=_count, help="made-up papers of each kind (default: the protocol's, 40)")
    b.add_argument("--out", help="the folder for results.json, the ledger and the raw replies")
    b.add_argument("--seed", type=int, help="the seed of the made-up papers (default: the protocol's, 41)")
    b.add_argument("--rescore", metavar="FOLDER", help="score the replies kept in FOLDER/raw again, making no call")
    o = sub.add_parser("link-paper", help="Part B on one paper's JATS XML (two paid model calls)")
    o.add_argument("--xml", required=True, help="the paper's JATS XML file")
    o.add_argument("--out", help="a private folder for result.json, the ledger and the raw replies")
    o.add_argument("--source", required=True, choices=("registered", "screening"),
                   help="what raised the paper: a registered check, or the private screening pass")
    o.add_argument("--record", help="the frozen record of that protocol file (default: protocol/FROZEN.json)")
    o.add_argument("--pins", help="the frozen protocol file with the [claim_check] table (default: protocol/protocol.toml)")
    for paid in (b, o):
        paid.add_argument("--dry-run", action="store_true", help="print the calls and their worst-case cost; call nothing")
        paid.add_argument("--budget", help="the most to spend, in dollars")
        paid.add_argument("--past-pause", action="store_true", help="go on past 80%% of the budget")
        paid.add_argument("--until-budget", action="store_true",
                          help="start though the worst case of all calls is over the budget, and stop before the "
                               "first call that could cross it")
        paid.add_argument("--protocol", default=str(DEFAULT_PROTOCOL))
    return parser


def _report(name: str, m: dict) -> bool:
    print(f"{name}: " + ", ".join(f"{k} {m[k]}" for k in KEYS))
    held = gates(m)
    for gate, ok in held:
        print(f"  {'PASS' if ok else 'FAIL'}  {gate}")
    return all(ok for _, ok in held)


def _calibrate(args) -> int:
    settings = load_settings(args.protocol)
    total, ok = dict.fromkeys(KEYS, 0), True
    for seed in SEEDS:
        items = make_items(seed, args.honest, args.held, args.planted)
        m = measure(items, settings)
        total = {k: total[k] + m[k] for k in KEYS}
        ok = _report(f"seed {seed}", m) and ok
        for truth, sentence in failures(items, settings)[: args.show]:
            print(f"    {truth}: {sentence}")
    ok = _report("total", total) and ok
    return 0 if ok else 1


def _refuse(why: str) -> int:
    print(f"refused: {why}", file=sys.stderr)
    return 2


_STOPPED = {"budget": 3, "pause": 4, "error": 5}


def _why_refused(args) -> str | None:
    if args.budget is None:
        return "--budget is needed for paid calls (--dry-run shows their worst-case cost)"
    return "--out is needed" if args.out is None else None


def _rescore(args, settings, models, n: int, seed: int) -> int:
    from . import link_calibrate as lc

    if args.out is None:
        return _refuse("--out is needed")
    if args.budget is not None or args.dry_run:
        return _refuse("--rescore makes no call: it takes no --budget and no --dry-run")
    try:
        r = lc.rescore(settings, Path(args.rescore), models, n, seed)
    except ValueError as e:
        return _refuse(str(e))
    lc.write_rescore(r, Path(args.out))
    print(lc.rescore_text(r))
    return 0 if r["passed"] else 1


def _link_calibrate(args) -> int:
    # Imported here so that Part A runs without the model client and lead_tools.
    from table_check.llm.budget import Budget, parse_dollars

    from . import link_calibrate as lc
    from .link_synth import make_papers

    settings, models = load_settings(args.protocol), lc.load_reader_models()
    n = args.papers_per_kind or settings.linking.papers_per_kind
    seed = settings.linking.seed if args.seed is None else args.seed
    if args.rescore is not None:
        return _rescore(args, settings, models, n, seed)
    if args.dry_run:
        plan = lc.plan_calls(make_papers(seed, n), models, settings)
        what = f"made-up papers: {len(plan) // 2} ({n} of each kind, seed {seed})"
        print(lc.plan_text(plan, models, settings, what))
        return 0
    if why := _why_refused(args):
        return _refuse(why)
    try:
        r = lc.calibrate_links(settings, Budget(parse_dollars(args.budget), args.past_pause), Path(args.out), models, n,
                               until_budget=args.until_budget, seed=seed)
    except ValueError as e:
        return _refuse(str(e))
    except ImportError as e:
        return _refuse(f"a package is not installed: {e.name}")
    print(lc.report_text(r))
    if r["stopped"]:
        return _STOPPED[r["stopped"]]
    return 0 if r["passed"] else 1


def _link_paper(args) -> int:
    from table_check.llm.budget import Budget, parse_dollars

    from . import link_calibrate as lc
    from . import link_paper as lp

    if not args.dry_run and (why := _why_refused(args)):
        return _refuse(why)
    try:
        settings, models = load_settings(args.protocol), lc.load_reader_models()
    except (OSError, ValueError, KeyError, TypeError) as e:
        return _refuse(f"the settings cannot be read ({type(e).__name__})")
    try:
        paper = lp.load_paper(args.xml)
        if args.dry_run:
            print(lc.plan_text(lc.plan_calls([paper], models, settings), models, settings, "one paper"))
            return 0
        pins = lp.require_pins(args.pins or lp.DEFAULT_PINS, args.protocol, args.record or lp.DEFAULT_RECORD)
        r = lp.link_one(paper, settings, Budget(parse_dollars(args.budget), args.past_pause), Path(args.out), models,
                        source=args.source, pins=pins)
    except ValueError as e:
        return _refuse(str(e))
    except ImportError as e:
        return _refuse(f"a package is not installed: {e.name}")
    print(lp.report_text(r))
    return _STOPPED[r["stopped"]] if r["stopped"] else 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles and pipes are not UTF-8 by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    if args.command == "link-calibrate":
        return _link_calibrate(args)
    if args.command == "link-paper":
        return _link_paper(args)
    if args.command != "calibrate":
        parser.print_usage(sys.stderr)
        return 2
    return _calibrate(args)


if __name__ == "__main__":
    sys.exit(main())
