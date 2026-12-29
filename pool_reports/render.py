"""report.md and report.json, built from the same rows."""
from __future__ import annotations

import json

from .build import AFTER_NOTE, BEFORE_NOTE, MIN_CHECKED
from .read import STOPPED_VALUES

DEFINITIONS_HEADING = "## Definitions"
END_OF_DEFINITIONS = "## What this report does not show"

DEFINITIONS = f"""{DEFINITIONS_HEADING}

1. Paper accepted: a row of papers.jsonl with accepted true.
2. Paper checked: an accepted paper with at least one table whose outcome status is clean or flags. Papers not read by the cut step, and papers with no table tested (all tables skipped, untestable, disagreed or held, or no table found), are counted in their own columns and are not "checked". Tables tested: the number of such tables. Held tables (status exception) are counted in their own column.
3. Flag: a flag of an outcome file that is not held by rule 3. Held flags and held tables are counted in their own columns.
4. Flag after verification: per flag, from its verification record: its tier (1, 2 or none), where it stopped (corrections, re-read, innocent-explanation read, or not stopped; a stop at the re-read is split into "Re-read did not match" and "Re-read not made or not readable"), whether it is a Tier 2 candidate, and whether it rests on a loosened rule. A flag with no verification record is "not yet verified".
5. Removed by published corrections: a flag whose verification record stopped at the corrections step and whose record says a correction is on record. Every other flag stopped at the corrections step (the PDF is the accepted manuscript, the lookup failed or was not known, or a retraction recorded separately) is counted in its own column, "Stopped at the corrections and version step for another reason". Neither kind gives its paper a flag.
6. Paper with a flag: a checked paper with at least one flag that has a tier (1 or 2) after verification and was not stopped at the corrections step. It is the unit of every rate and comparison. A rate is papers with a flag out of papers checked in batches whose verification is finished, with its Wilson 95% interval.
7. Topic of a paper: for pools 3 and 4, the topics of its row. For pool 2, the topics of its row (version 1.2) plus the added topics, tagged by the checker's own tagger from the title and abstract recorded in the batch, with the phrases of the protocol's top-level topic list; a paper with no abstract is tagged from its title alone. The first pool has no topics. A paper can carry several topics and is counted under each.
8. Part of a third-pool paper: the part of its row.
9. Pool 2, added topics: batches drawn before version 1.3 was posted ("{BEFORE_NOTE}") and batches drawn after ("{AFTER_NOTE}") are separate rows. The draw time is the batch's line in the register of batches; the posting date is a local date on the posting machine and the register's stamp is UTC, so a batch counts as after only when its UTC draw date is at least two days later than the posting date (draw date later than the posting date plus one day), and as before otherwise; if no posting date is recorded every batch counts as before.
10. A batch whose verification is not finished (a flag has no verification record) is listed as "verification not finished"; its flags are left out of every flag column and every rate, and its flags with no record are counted under "not yet verified". A batch whose run is not finished (its summary lists tables the run could not read) is listed as "run not finished", with how many; it is treated the same way. Each batch is listed with the first 12 characters of the protocol checksum its run was made under.
11. Pools are never added together except in the one line giving flags with a tier after verification for all pools beside each pool's own.
12. A comparison is made only where asked for, within one pool, and only when both rows have at least {MIN_CHECKED} checked papers (counted as in 6)."""

NOT_SHOWN = f"""{END_OF_DEFINITIONS}

- It does not rank pools, parts or topics, and it makes no statement about how one row stands against another except in a comparison that was asked for.
- It does not read the project owner's review of flags, the outside reader, or the printed pages; "flags with a tier after verification" is a count of verification records.
- It does not show any paper's identity; paper ids are in report.json only.
- Rows with no papers or no flags are printed with zeros."""

COLUMNS = (("Row", None), ("Accepted", "accepted"), ("Checked", "checked"), ("Not read", "not_read"),
           ("No table tested", "no_table_tested"), ("Tables tested", "tables_tested"), ("Flags", "flags"),
           ("Tier 1", "tier1"), ("Tier 2", "tier2"), ("No tier", "no_tier"),
           ("Tier 2 candidates", "tier2_candidates"), ("On a loosened rule", "loosened"),
           ("Removed by corrections", "removed_by_corrections"),
           ("Stopped at the corrections and version step for another reason", "stopped_corrections_other"),
           ("Re-read did not match", "stopped_reread_no_match"),
           ("Re-read not made or not readable", "stopped_reread_unmade"),
           ("Stopped at innocent-explanation read", "stopped_innocent"), ("Not yet verified", "not_yet_verified"),
           ("Held tables", "held_tables"), ("Held flags", "held_flags"), ("Papers with a flag", "papers_with_flag"),
           ("Out of checked", "checked_in_finished_batches"), ("Rate", "rate"), ("Wilson 95% interval", "interval"))


def pct(x: float) -> str:
    return f"{x * 100:.2f}%"


def pp(x: float) -> str:
    return f"{x * 100:.2f} percentage points"


def row_label(r: dict) -> str:
    if r["period"] == "before":
        return f"{r['label']} (batches drawn before version 1.3 was posted; {r['note']})"
    if r["period"] == "after":
        return f"{r['label']} (batches drawn after version 1.3 was posted; {r['note']})"
    return r["label"]


def cell(r: dict, key: str | None) -> str:
    if key is None:
        return row_label(r)
    v = r[key]
    if key == "rate":
        return "none" if v is None else pct(v)
    if key == "interval":
        return "none" if v is None else f"{pct(v[0])} to {pct(v[1])}"
    return "n/a" if v is None else str(v)


def render_md(report: dict) -> str:
    out = ["# Pool, part and topic report (protocol version 1.3)", "", "## What was read", ""]
    p = report["protocol"]
    for pool, d in report["pools"].items():
        out.append(f"- Pool {pool}: {len(d['batches'])} batch(es), {sum(b['accepted'] for b in d['batches'])} accepted papers.")
    out += ["", f"- Protocol checksum (sha256): {p['sha256']}",
            f"- Checker: {p['checker']}",
            f"- Protocol posted on: {p['posted_on'] or 'not recorded'}",
            f"- Wilson z: {p['wilson_z']}",
            f"- Inputs checksum (sha256): {report['inputs_sha256']}", "", DEFINITIONS, "", NOT_SHOWN, ""]
    for pool, d in report["pools"].items():
        out += [f"## Pool {pool}", "", "Batches:", ""]
        for b in d["batches"]:
            line = (f"- Batch {b['index']}: {b['accepted']} accepted papers; {b['verification']}; "
                    f"run made under protocol {b['run_protocol_sha256_12']}")
            if b["run"] == "run not finished":
                line += f"; run not finished: {b['unreadable_tables']} tables unreadable (flags left out, as above)"
            if b["flags_not_yet_verified"]:
                line += f"; {b['flags_not_yet_verified']} of {b['flags']} flags not yet verified"
            if b["period"]:
                line += f"; drawn {b['drawn_on']} ({b['period']} posting)"
            if b["stopped"]:
                line += f"; the draw stopped: {b['stopped'] if b['stopped'] in STOPPED_VALUES else '(other)'}"
            if not b["cut_index_found"]:
                line += "; the cut step's table index was not found (papers not read are not known)"
            out.append(line)
        out += ["", "| " + " | ".join(h for h, _ in COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
        for r in d["rows"]:
            out.append("| " + " | ".join(cell(r, k) for _, k in COLUMNS) + " |")
        out.append("")
    rv = report["flags_with_a_tier"]
    out += ["## Flags with a tier after verification (Tier 1 or Tier 2)", "",
            "By pool: " + "; ".join(f"pool {k}: {v}" for k, v in rv["by_pool"].items())
            + f". All pools together: {rv['all_pools']}.", ""]
    if report["comparisons"]:
        out += ["## Comparisons asked for", ""]
        for c in report["comparisons"]:
            out += _render_comparison(c)
    return "\n".join(out).rstrip("\n") + "\n"


def _render_comparison(c: dict) -> list[str]:
    head = f"- Pool {c['pool']}: {c['row_a']} and {c['row_b']}."
    lines = [head, f"  - {c['row_a']}: {c['papers_with_flag_a']} papers with a flag out of {c['checked_a']} checked.",
             f"  - {c['row_b']}: {c['papers_with_flag_b']} papers with a flag out of {c['checked_b']} checked."]
    if not c["compared"]:
        lines.append(f"  - not compared: fewer than {MIN_CHECKED} checked papers in at least one")
        return lines
    ia, ib, di = c["interval_a"], c["interval_b"], c["difference_interval"]
    lines += [f"  - {c['row_a']}: rate {pct(c['rate_a'])}, Wilson 95% interval {pct(ia[0])} to {pct(ia[1])}.",
              f"  - {c['row_b']}: rate {pct(c['rate_b'])}, Wilson 95% interval {pct(ib[0])} to {pct(ib[1])}.",
              f"  - Difference of the two rates (first row minus second): {pp(c['difference'])}, 95% interval "
              f"{pp(di[0]).replace(' percentage points', '')} to {pp(di[1])} (Newcombe's method from the two Wilson intervals)."]
    if c["shared_papers"]:
        lines.append(f"  - {c['shared_papers']} checked papers are in both rows; the interval treats the rows as separate.")
    return lines


def render_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
