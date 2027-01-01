"""The two separate counters of rule S2 must give the same numbers on 200 made-up workbooks."""
import importlib.util
import random
import sys
from pathlib import Path

import pytest

from data_check import grid
from data_check.reader import read_file

from .builders import write_xlsx

TOOL = Path(__file__).resolve().parents[2] / "tools" / "recount_triplets.py"
spec = importlib.util.spec_from_file_location("recount_triplets", TOOL)
recount = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = recount  # dataclasses look their own module up by name
spec.loader.exec_module(recount)

SEED = 20270101
FILES = 200
WORDS = ["leaf", "tea", "pot", "soil", "window", "desk", "hall", "seed"]
SUMMARY = ["mean", "SD", "Mean (cm)", "upper", "lower", "total", "SEM", "SD1", "log2", "sd_2"]


def honest(rng, places):
    return [round(rng.uniform(1, 9), places) for _ in range(3)]


def planted(rng, places, layout="random"):
    """Three values in a line; their order is random, or always the same one for a fixed layout."""
    unit = 10 ** places
    middle, step = rng.randint(3 * unit, 90 * unit), rng.randint(1, 2 * unit)
    off = rng.choice([0, 0, 0, 1, 2])  # the middle value is sometimes off by a digit or two in the last place
    values = [(middle - step) / unit, (middle + off) / unit, (middle + step) / unit]
    if layout == "random":
        rng.shuffle(values)
    elif layout == "repeats":
        values = [values[0], values[2], values[1]]
    elif layout == "centre_first":
        values = [values[1], values[2], values[0]]
    return values


def triple(rng, share, layout="random"):
    places = rng.choice([1, 2, 2, 2, 3, 4])
    return planted(rng, places, layout) if rng.random() < share else honest(rng, places)


def across(rng):
    """Rows of side-by-side values, one run or several, with or without headers and row labels."""
    share, layout = rng.choice([0, 0.1, 0.5, 0.9]), rng.choice(["random", "random", "repeats", "centre_first"])
    width = rng.choice([3, 3, 6, 9, 12, 15, 18, rng.randint(3, 18)])
    labelled = rng.random() < 0.4
    rows = []
    for _ in range(rng.randint(1, 14)):
        values = [v for _ in range(width // 3 + 1) for v in triple(rng, share, layout)][:width]
        chance = rng.random()
        if chance < 0.06:
            values[rng.randrange(width)] = None
        elif chance < 0.12:
            values[rng.randrange(width)] = rng.choice(["lost", "n.d."])
        elif chance < 0.18:
            values = [rng.randint(1, 60) for _ in range(width)]
        elif chance < 0.24:
            start, step = rng.randint(1, 9) * 0.25, rng.choice([0.25, 0.5, 1.25])
            values = [start + step * k for k in range(width)]
        label = rng.choice(WORDS + ["mean"]) if rng.random() < 0.9 else None
        rows.append(([label] if labelled else []) + values)
    return header(rng, rows, width + labelled)


def header(rng, rows, width):
    top = []
    if rng.random() < 0.6:
        names = SUMMARY if rng.random() < 0.2 else WORDS
        if rng.random() < 0.4:
            top.append([rng.choice(WORDS + ["mean"]) if c % 3 == 0 else None for c in range(width)])
        head = [rng.choice(names) for _ in range(width)]
        if rng.random() < 0.3:
            head[rng.randrange(width)] = rng.choice(SUMMARY)
        top.append(head)
        top += [[None] * width for _ in range(rng.choice([0, 0, 0, 1, 2]))]
    return top + rows


def down(rng):
    """Top-to-bottom runs, mostly of three, set apart by blank columns and blank rows."""
    share = rng.choice([0, 0.5, 0.9])
    columns = rng.randint(1, 6)
    rows = []
    for _ in range(rng.randint(1, 6)):
        length = rng.choice([3, 3, 3, 4, 6])
        stacks = [(triple(rng, share) + triple(rng, share))[:length] for _ in range(columns)]
        for r in range(length):
            rows.append([v for stack in stacks for v in (stack[r], None)])
        rows.append([None] * (2 * columns))
    return header(rng, rows, 2 * columns)


def mean_table(rng):
    """A labelled table of a mean and its spread, next to a column of single values."""
    rows = [[rng.choice(WORDS), round(rng.uniform(2, 9), 2), round(rng.uniform(0.1, 1), 2),
             round(rng.uniform(2, 9), 2)] for _ in range(rng.randint(2, 9))]
    return [["item", "mean", "SD", "height"]] + rows


def under_one_header(rng):
    """Two to four blocks of the same width with one header row, set apart by blank rows."""
    width = rng.choice([3, 6, 9])
    names = [rng.choice(WORDS + ["SD1", "mean"]) if rng.random() < 0.3 else rng.choice(WORDS) for _ in range(width)]
    rows = [[rng.choice(WORDS + ["mean"])] + [None] * (width - 1)] if rng.random() < 0.4 else []
    rows.append(names)
    for _ in range(rng.randint(2, 4)):
        for _ in range(rng.randint(3, 6)):
            rows.append([v for _ in range(width // 3) for v in triple(rng, 0.5)])
        rows += [[None] * width for _ in range(rng.choice([1, 1, 2, 3, 4]))]
    return rows


def lone_header(rng):
    """One top-to-bottom group of three under a single header cell."""
    gap = [[None] for _ in range(rng.choice([0, 0, 1, 2, 3, 4]))]
    return [[rng.choice(WORDS + SUMMARY)]] + gap + [[v] for v in triple(rng, 0.7)]


def zero_first_row(rng):
    """A table whose first row is all zero, directly above the other rows or set apart from them."""
    width = rng.choice([3, 6, 9])
    gap = [[None] * width for _ in range(rng.choice([0, 0, 1, 2]))]
    body = [[v for _ in range(width // 3) for v in triple(rng, 0.5)] for _ in range(rng.randint(3, 7))]
    return header(rng, [[0] * width] + gap + body, width)


LAYOUTS = [across, across, down, down, mean_table, under_one_header, lone_header, zero_first_row]


def typed(rng, value, zeros):
    """A value as typed in a csv file, sometimes with zeros at the end."""
    if value is None:
        return ""
    if zeros and isinstance(value, float) and rng.random() < 0.5:
        return str(value) + "0" * rng.randint(1, 2)
    return str(value)


def beside(rng, left, right):
    """Two tables next to each other with a blank column between them, the second one starting lower or not."""
    right = [[] for _ in range(rng.randint(0, 3))] + right
    width = max(len(r) for r in left)
    left = left + [[] for _ in range(len(right) - len(left))]
    return [row + [None] * (width + 1 - len(row)) + (right[i] if i < len(right) else []) for i, row in enumerate(left)]


def made_up_sheet(rng):
    parts = [rng.choice(LAYOUTS)(rng) for _ in range(rng.randint(1, 3))]
    rows = parts[0]
    for part in parts[1:]:
        if rng.random() < 0.35:
            rows = beside(rng, rows, part)
        else:
            rows = rows + [[] for _ in range(rng.randint(1, 5))] + part
    return rows


def write_file(folder, number):
    rng = random.Random(SEED + number)
    if number % 2:
        path = folder / f"made_up_{number}.csv"
        zeros = rng.random() < 0.5
        lines = [",".join(typed(rng, v, zeros) for v in row) for row in made_up_sheet(rng)]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path
    sheets = [{"name": f"sheet {k}", "rows": made_up_sheet(rng)} for k in range(rng.choice([1, 1, 2]))]
    return write_xlsx(folder / f"made_up_{number}.xlsx", sheets)


def first_counter(path):
    counts = grid.total_triples([grid.count_triples(sheet) for sheet in read_file(path).sheets])
    return counts.tested, counts.even, tuple(counts.middle)


def second_counter(path):
    counts = recount.count_file(path)
    return counts.tested, counts.even, counts.middle


@pytest.mark.parametrize("number", range(FILES))
def test_both_counters_agree(tmp_path, number):
    path = write_file(tmp_path, number)
    assert read_file(path).skipped is None
    assert second_counter(path) == first_counter(path)


def test_unreadable_file_gives_a_line_not_an_error(tmp_path, capsys):
    bad = tmp_path / "broken.xlsx"
    bad.write_bytes(b"not a workbook")
    assert recount.main([str(bad), str(tmp_path / "absent.csv")]) == 1
    assert capsys.readouterr().out.count("not read") == 2
