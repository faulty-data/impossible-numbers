"""Runs Data Check on one downloaded file and writes its result as JSON. Run in a child process with limits.

Usage: python -I check_one.py <src dir> <file path> <file name> <out.json>
"""
import dataclasses, decimal, fractions, json, sys

sys.path.insert(0, sys.argv[1])
from data_check.check import check_file  # noqa: E402
from data_check.reader import Series, read_file  # noqa: E402

SKIP = {"cells", "grid", "series"}


def plain(x, depth=0):
    if isinstance(x, Series):
        return {"sheet": x.sheet, "column": x.column, "first_row": x.first_row, "last_row": x.last_row,
                "heading": x.heading, "hidden": x.hidden}
    if dataclasses.is_dataclass(x) and depth < 4:
        return {f.name: plain(getattr(x, f.name), depth + 1) for f in dataclasses.fields(x) if f.name not in SKIP}
    if isinstance(x, (list, tuple)):
        if len(x) > 2000:
            return {"truncated": len(x)}
        return [plain(v, depth + 1) for v in x]
    if isinstance(x, (decimal.Decimal, fractions.Fraction)):
        return str(x)
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return repr(x)[:200]


def main():
    _, _, path, name, out = sys.argv
    fc = check_file(read_file(path), name)
    keep = [m for m in fc.matches if m.outcome == "flagged" or (m.rule == "duplicate_rows" and m.outcome != "below_bar")]
    result = {
        "format": fc.format, "sha256": fc.sha256, "skipped": fc.skipped, "set_aside": fc.set_aside,
        "sheets": fc.sheets, "series": fc.series, "eligible": fc.eligible, "pairs": fc.pairs,
        "series_skipped": plain(fc.series_skipped), "too_many": list(fc.too_many),
        "counts": [[r, o, why, n] for (r, o, why), n in fc.counts],
        "matches": [{"rule": m.rule, "outcome": m.outcome, "reason": m.reason, "item": plain(m.item)} for m in keep[:200]],
        "matches_total": len(keep),
        "duplicates": [{k: plain(getattr(s, k)) for k in ("sheet", "records", "compared", "group_count", "flagged", "duplicated",
                                                          "share", "large", "not_compared", "too_many")
                        if hasattr(s, k)} for s in fc.duplicates],
    }
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh)


main()
