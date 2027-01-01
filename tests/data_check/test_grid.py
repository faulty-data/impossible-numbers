"""Rules S1 (a column that is the average of others) and S2 (groups of three in a perfect line) on made-up sheets."""
from __future__ import annotations

import random
import time
from dataclasses import replace
from fractions import Fraction
from itertools import combinations

import openpyxl
import pytest

from data_check.cells import BLANK, Cell, float_cell
from data_check.grid import (SlotCounts, TripleParams, _chance, _whole_multiples_chance, _Work, count_triples,
                             find_averaged, total_triples, triples_verdict)
from data_check.reader import Sheet, read_file

from .builders import write_text

NAMES = ["R1", "R2", "R3", "R4", "R5", "R6"]


# ---------------------------------------------------------------------------------------------------------------
# helpers


def saved(tmp_path, rows, name="Plants"):
    """The rows written as plain values with openpyxl and read back through the package's reader."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = name
    for r, row in enumerate(rows, 1):
        for c, value in enumerate(row, 1):
            if value is not None:
                ws.cell(r, c, value)
    path = tmp_path / "made_up.xlsx"
    wb.save(path)
    read = read_file(path)
    assert read.skipped is None
    return read.sheets[0]


def in_memory(rows, name="Plants"):
    width = max(len(r) for r in rows)
    grid = []
    for row in rows:
        cells = [BLANK if v is None else Cell("text", v, None) if isinstance(v, str) else float_cell(float(v))
                 for v in row]
        grid.append(tuple(cells + [BLANK] * (width - len(cells))))
    return Sheet(name, False, len(grid), width, (), tuple(grid))


def exchanged(rows):
    width = max(len(r) for r in rows)
    full = [list(r) + [None] * (width - len(r)) for r in rows]
    return [list(col) for col in zip(*full)]


def readings(seed, rows, columns, decimals=2):
    rng = random.Random(seed)
    return [[round(rng.uniform(1, 10), decimals) for _ in range(columns)] for _ in range(rows)]


def sheet_rows(data, headers=None, label="Tea"):
    return [[label], list(headers or NAMES[:len(data[0])])] + data


def a1_data(rows=5, seed=11):
    """Six columns between 10.00 and 90.00; the third is the average of the first and the fifth, to one decimal."""
    rng = random.Random(seed)
    data = [[round(rng.uniform(10, 90), 2) for _ in range(6)] for _ in range(rows)]
    for row in data:
        row[2] = round((row[0] + row[4]) / 2, 1)
    return data


def cents(rng):
    """Hundredths, the last digit not zero, so that the stored number keeps its two decimals."""
    return rng.randrange(200, 800) * 10 + rng.randrange(1, 10)


def plain(*values):
    return all(v % 10 for v in values)


def groups_of_three(rng, total, even, positions=None):
    """`total` groups, the first `even` of them evenly spaced with the middle value at the given positions; shuffled.

    All have two decimals and a visible step; the others miss an even spacing by more than rounding.
    """
    out = []
    while len(out) < total:
        i = len(out)
        if i < even:
            middle, step = cents(rng), rng.randrange(25, 900)
            ends = [middle - step, middle + step]
            if not plain(*ends):
                continue
            rng.shuffle(ends)
            ends.insert(positions[i] if positions else rng.randrange(3), middle)
            out.append([v / 100 for v in ends])
        else:
            values = [cents(rng) for _ in range(3)]
            low, middle, high = sorted(values)
            if high - low >= 50 and abs(low + high - 2 * middle) > 5:
                out.append([v / 100 for v in values])
    rng.shuffle(out)
    return out


def side_by_side(groups, per_row=3):
    return [[v for g in groups[i:i + per_row] for v in g] for i in range(0, len(groups), per_row)]


def top_to_bottom(groups, per_strip=6):
    """Each group down one column, a blank column between columns and a blank row between strips."""
    rows = []
    for i in range(0, len(groups), per_strip):
        strip = groups[i:i + per_strip]
        if rows:
            rows.append([])
        for k in range(3):
            rows.append([v for g in strip for v in (g[k], None)][:-1])
    return rows


R9 = [f"R{i}" for i in range(1, 10)]


def outcome(counts):
    return triples_verdict(counts).outcome


# ---------------------------------------------------------------------------------------------------------------
# Rule S1, tests A1 to A14


def only_result(report):
    assert len(report) == 1
    return report[0]


def separate(report, count=1, exchanged=False):
    """No result, and `count` averages left out because no other average shares their sources."""
    tally = report.exchanged_tally if exchanged else report.tally
    return list(report) == [] and tally.skipped["separate_averages"] == count


def test_a1_average_of_two_columns(tmp_path):
    assert separate(find_averaged(saved(tmp_path, sheet_rows(a1_data()))))


def test_a1_as_csv_keeps_the_typed_zero(tmp_path):
    data = [[21.00, 52.10, 25.00, 61.90, 29.00, 84.40], [22.00, 31.30, 31.50, 42.90, 41.00, 66.60],
            [33.00, 88.20, 42.00, 74.10, 51.00, 17.70], [44.00, 12.90, 53.50, 22.90, 63.00, 81.10],
            [55.00, 76.10, 36.00, 18.90, 17.00, 33.30]]
    top = ["Tea,,,,,", ",".join(NAMES)]
    lines = [",".join(f"{v:.2f}" for v in row) for row in data]
    sheet = read_file(write_text(tmp_path / "made_up.csv", "\n".join(top + lines) + "\n")).sheets[0]
    assert sheet.grid[2][2].text == "25.00" and sheet.grid[3][2].text == "31.50"
    assert separate(find_averaged(sheet))
    # the typed zeros make the tolerance half of 0.01, so a difference of 0.01 is no longer within half a unit
    for row in data:
        row[0] += 0.02
    lines = [",".join(f"{v:.2f}" for v in row) for row in data]
    sheet = read_file(write_text(tmp_path / "moved.csv", "\n".join(top + lines) + "\n")).sheets[0]
    assert separate(find_averaged(sheet), 0)


def test_a2_one_row_changed(tmp_path):
    # not the sheet of A1: there columns 1 and 5 are close together in two rows, and with a third row missing
    # the chance product is 3 in a million
    data = a1_data(seed=12)
    data[2][2] = round(data[2][2] + 0.3, 1)
    assert separate(find_averaged(saved(tmp_path, sheet_rows(data))))


def test_a3_two_rows_changed(tmp_path):
    data = a1_data()
    for r in (1, 3):
        data[r][2] = round(data[r][2] + 0.3, 1)
    assert list(find_averaged(saved(tmp_path, sheet_rows(data)))) == []


def test_a4_labelled_mean(tmp_path):
    report = find_averaged(saved(tmp_path, sheet_rows(a1_data(), ["R1", "R2", "Mean", "R4", "R5", "R6"])))
    assert list(report) == []
    assert report.tally.skipped == {
        "labelled": 1, "too_few_rows": 0, "numeric_headers": 0,
        "too_wide": 0, "ordered_series": 0, "separate_averages": 0, "too_large": 0,
        "running_numbers": 0}
    assert report.tally.tested == 5


def test_a5_three_rows(tmp_path):
    report = find_averaged(saved(tmp_path, sheet_rows(a1_data(rows=3))))
    assert list(report) == []
    assert report.tally.tested == 0
    assert report.tally.skipped == {
        "labelled": 0, "too_few_rows": 6, "numeric_headers": 0,
        "too_wide": 0, "ordered_series": 0, "separate_averages": 0, "too_large": 0,
        "running_numbers": 0}


def test_a6_same_values_in_three_rows(tmp_path):
    data = a1_data()
    for r in (0, 2, 4):
        data[r][4] = data[r][0]
        data[r][2] = round(data[r][0], 1)
    assert list(find_averaged(saved(tmp_path, sheet_rows(data)))) == []


def test_a7_average_beside_its_three_columns(tmp_path):
    data = readings(17, 5, 4)
    for row in data:
        row[3] = round(sum(row[:3]) / 3, 1)
    assert list(find_averaged(saved(tmp_path, sheet_rows(data)))) == []


def test_a8_average_of_three_columns(tmp_path):
    data = a1_data(seed=18)
    for row in data:
        row[2] = round(row[2] + 7.77, 2)
        row[1] = round((row[0] + row[3] + row[5]) / 3, 1)
    assert separate(find_averaged(saved(tmp_path, sheet_rows(data))))


def test_a9_a_thousand_honest_sheets(tmp_path):
    found = []
    for seed in range(1000):
        rows = sheet_rows(readings(5000 + seed, 8, 6))
        sheet = saved(tmp_path, rows) if seed < 60 else in_memory(rows)
        report = find_averaged(sheet)
        assert report.tally.tested == 6 and report.exchanged_tally.tested == 8
        found.extend(report)
    assert found == []


def test_in_memory_sheets_equal_the_ones_read_from_a_file(tmp_path):
    rows = sheet_rows(readings(5000, 8, 6))
    assert saved(tmp_path, rows).grid == in_memory(rows).grid


def test_a10_rows_and_columns_exchanged(tmp_path):
    assert separate(find_averaged(saved(tmp_path, exchanged(sheet_rows(a1_data())))), exchanged=True)


def test_a11_two_repeats_then_their_average_twice(tmp_path):
    data = readings(21, 5, 6)
    for row in data:
        row[2] = round((row[0] + row[1]) / 2, 1)
        row[5] = round((row[3] + row[4]) / 2, 1)
    assert list(find_averaged(saved(tmp_path, sheet_rows(data)))) == []


def steady(rng, rows):
    data = []
    for _ in range(rows):
        start, step = rng.randrange(100, 900), rng.randrange(11, 99)
        data.append([(start + step * k) / 100 for k in range(6)])
    return data


@pytest.mark.parametrize("between", [[], [[]]], ids=["directly above", "a blank row between"])
def test_a12_number_headers(tmp_path, between):
    rows = [["Tea"], [0, 1, 2, 3, 4, 5]] + between + steady(random.Random(22), 5)
    report = find_averaged(saved(tmp_path, rows))
    assert list(report) == []
    assert report.tally.tested == 0
    assert report.tally.skipped == {
        "labelled": 0, "too_few_rows": 0, "numeric_headers": 6,
        "too_wide": 0, "ordered_series": 0, "separate_averages": 0, "too_large": 0,
        "running_numbers": 0}


def test_a_column_with_a_number_only_in_the_axis(tmp_path):
    rows = [["Tea"], [0, 1, 2, 3, 4, 5, 6]] + steady(random.Random(22), 5)
    report = find_averaged(saved(tmp_path, rows))
    assert list(report) == [] and report.tally.skipped["numeric_headers"] == 6
    rows[1] = [None] * 7 + [0, 1, 2]
    assert find_averaged(saved(tmp_path, rows)).tally.skipped["ordered_series"] == 6


def test_a13_full_precision_averages(tmp_path):
    data = a1_data()
    for row in data:
        row[2] = (row[0] + row[4]) / 2
    assert separate(find_averaged(saved(tmp_path, sheet_rows(data))))


def test_a14_a_summary_word_inside_a_longer_word(tmp_path):
    headers = ["R1", "R2", "Concentration", "R4", "R5", "R6"]
    report = find_averaged(saved(tmp_path, sheet_rows(a1_data(), headers)))
    assert separate(report) and report.tally.skipped["labelled"] == 0


def sheets_reported(tmp_path, make, sheets=50):
    """How many of the made-up sheets give a result; the first five are written to a file and read back."""
    count = 0
    for seed in range(sheets):
        rows = make(random.Random(7000 + seed))
        count += bool(find_averaged(saved(tmp_path, rows) if seed < 5 else in_memory(rows)))
    return count


def value(rng, low=1, high=10, decimals=2):
    return round(rng.uniform(low, high), decimals)


def test_a15_repeats_then_their_averages(tmp_path):
    def make(rng):
        rows = [["Tea1", "Tea2", "Shade1", "Shade2", "Tea", "Shade"]]
        for _ in range(6):
            a, b, c, d = (value(rng) for _ in range(4))
            rows.append([a, b, c, d, (a + b) / 2, (c + d) / 2])
        return rows
    assert sheets_reported(tmp_path, make) == 0


def test_a16_averages_copied_at_the_right(tmp_path):
    def make(rng):
        rows = [["Tea 1", "Tea 2", "Tea", "Shade 1", "Shade 2", "Shade", "Tea", "Shade"]]
        for _ in range(6):
            a, b, c, d = (value(rng) for _ in range(4))
            first, second = (a + b) / 2, (c + d) / 2
            rows.append([a, b, first, c, d, second, first, second])
        return rows
    assert sheets_reported(tmp_path, make) == 0


def test_a17_a_score_after_its_items(tmp_path):
    def make(rng):
        rows = [["Item A", "Item B", "Item C", "Age", "Hours", "Score"]]
        for _ in range(12):
            items = [rng.randint(1, 5) for _ in range(3)]
            rows.append(items + [rng.randint(20, 60), value(rng, 4, 9, 1), round(sum(items) / 3, 2)])
        return rows
    assert sheets_reported(tmp_path, make) == 0


@pytest.mark.parametrize("limits", [("Lower", "Upper"), ("2.5%", "97.5%")])
def test_a18_an_estimate_between_its_limits(tmp_path, limits):
    def make(rng):
        rows = [["Plot", "Plants", "Age", limits[0], "Estimate", limits[1]]]
        for i in range(6):
            middle, half = rng.randrange(200, 900), rng.randrange(20, 90)
            rows.append([f"Plot {i + 1}", rng.randint(20, 90), value(rng, 20, 60, 1), (middle - half) / 100,
                         middle / 100, (middle + half) / 100])
        return rows
    assert sheets_reported(tmp_path, make) == 0


def test_a19_a_steady_rise_under_text_headers(tmp_path):
    def make(rng):
        return [[f"Week {i}" for i in range(1, 7)]] + steady(rng, 6)
    assert sheets_reported(tmp_path, make) == 0


def test_a20_a_week_filled_in_from_its_neighbours(tmp_path):
    def make(rng):
        rows = [["Time"] + NAMES] + [[f"Week {i}"] + [value(rng) for _ in range(6)] for i in range(1, 9)]
        rows[5][1:] = [(a + b) / 2 for a, b in zip(rows[4][1:], rows[6][1:])]
        return rows
    assert sheets_reported(tmp_path, make) == 0


@pytest.mark.parametrize("rows", [5, 8, 20])
def test_a21_whole_number_answers(tmp_path, rows):
    def make(rng):
        return [NAMES] + [[rng.randint(1, 5) for _ in range(6)] for _ in range(rows)]
    assert sheets_reported(tmp_path, make) == 0


def test_a21_small_one_decimal_values(tmp_path):
    def make(rng):
        return [NAMES] + [[value(rng, 0.1, 0.9, 1) for _ in range(6)] for _ in range(6)]
    assert sheets_reported(tmp_path, make) == 0


def test_a22_forty_eight_rows_of_four_measures(tmp_path):
    def make(rng):
        return [NAMES[:4]] + [[value(rng, 3, 8, 1) for _ in range(4)] for _ in range(48)]
    assert sheets_reported(tmp_path, make, sheets=200) == 0


def test_a23_thirty_columns(tmp_path):
    data = readings(23, 6, 30)
    for row in data:
        row[9] = (row[2] + row[20]) / 2
    sheet = saved(tmp_path, sheet_rows(data, [f"R{i}" for i in range(1, 31)]))
    start = time.perf_counter()
    report = find_averaged(sheet)
    assert time.perf_counter() - start < 2
    assert list(report) == []
    assert report.tally.tested == 0 and report.tally.skipped["too_wide"] == 30


def test_width_limit_is_24_in_both_directions(tmp_path):
    for columns, tested, wide in ((24, 24, 0), (25, 0, 25)):
        rows = sheet_rows(readings(24, 4, columns), [f"R{i}" for i in range(1, columns + 1)])
        for sheet_cells, side in ((rows, "tally"), (exchanged(rows), "exchanged_tally")):
            tally = getattr(find_averaged(saved(tmp_path, sheet_cells)), side)
            assert (tally.tested, tally.skipped["too_wide"]) == (tested, wide)


def test_a24_whole_numbers_one_to_nine(tmp_path):
    def make(rng):
        data = [[rng.randint(1, 9) for _ in range(6)] for _ in range(5)]
        for row in data:
            row[2] = (row[0] + row[4] + 1) // 2
        return sheet_rows(data)
    assert sheets_reported(tmp_path, make) == 0


def test_chance_worked_by_hand(tmp_path):
    data = overlapping(random.Random(61), 6)
    hits = find_averaged(saved(tmp_path, sheet_rows(data)))
    tried = 6 * (10 + 10)  # each of six columns with every pair and every three of the other five
    for hit, t, sources in zip(hits, (3, 4, 5), ((0, 1), (1, 2), (0, 2)), strict=True):
        expected = Fraction(tried)
        for row in data:
            cells = [Fraction(repr(row[c])) for c in (t, *sources)]
            typed = len(repr(row[t]).split(".")[1])
            expected *= Fraction(1, 10 ** typed) / (max(cells) - min(cells))
        assert (hit.matched, hit.counted, hit.chance) == (6, 6, expected)


def averages_with_repeats(order):
    """Six rows; `order` places a, b, their average A, c, d and their average C."""
    def make(rng):
        rows = [[{"A": "Tea", "a": "Tea a", "b": "Tea b", "C": "Shade", "c": "Shade a", "d": "Shade b"}[k] for k in order]]
        for _ in range(6):
            v = {k: value(rng) for k in "abcd"}
            v["A"], v["C"] = (v["a"] + v["b"]) / 2, (v["c"] + v["d"]) / 2
            rows.append([v[k] for k in order])
        return rows
    return make


@pytest.mark.parametrize("as_rows", [False, True])
def test_a25_each_average_before_its_repeats(tmp_path, as_rows):
    make = averages_with_repeats("AabCcd")
    assert sheets_reported(tmp_path, lambda rng: exchanged(make(rng)) if as_rows else make(rng)) == 0


def test_a26_both_averages_first(tmp_path):
    assert sheets_reported(tmp_path, averages_with_repeats("ACabcd")) == 0


def test_a27_a_score_before_its_items(tmp_path):
    def make(rng):
        rows = [["Score", "Item A", "Item B", "Item C", "Age", "Hours"]]
        for _ in range(12):
            items = [value(rng) for _ in range(3)]
            rows.append([round(sum(items) / 3, 2)] + items + [rng.randint(20, 60), value(rng, 4, 9, 1)])
        return rows
    assert sheets_reported(tmp_path, make) == 0


def test_a28_an_estimate_before_its_limits(tmp_path):
    def make(rng):
        rows = [["Estimate", "2.5%", "97.5%", "Plants", "Age"]]
        for _ in range(6):
            middle, half = rng.randrange(200, 900), rng.randrange(20, 90)
            rows.append([middle / 100, (middle - half) / 100, (middle + half) / 100, rng.randint(20, 90),
                         value(rng, 20, 60, 1)])
        return rows
    assert sheets_reported(tmp_path, make) == 0


@pytest.mark.parametrize("plot_number", [False, True], ids=["an uneven cell", "a plot number at the left"])
def test_a29_a_steady_rise_that_is_not_quite_even(tmp_path, plot_number):
    def make(rng):
        rows = steady(rng, 6)
        if plot_number:
            return [["Plot"] + [f"Week {i}" for i in range(1, 7)]] + [[i] + row for i, row in enumerate(rows, 1)]
        rows[0][3] = round(rows[0][3] + 0.37, 2)
        return [[f"Week {i}" for i in range(1, 7)]] + rows
    assert sheets_reported(tmp_path, make) == 0
    report = find_averaged(in_memory(make(random.Random(1))))
    assert report.tally.tested == 0 and report.tally.skipped["ordered_series"] == 6 + plot_number


def weeks_filled_on_a_line(growing):
    def make(rng):
        rows = [["Time"] + NAMES] + [[f"Week {i}"] + [value(rng) for _ in range(6)] for i in range(1, 9)]
        if growing:
            for week in range(2, 9):
                rows[week][1:] = [round(a + rng.uniform(0.2, 3), 2) for a in rows[week - 1][1:]]
        for k in (1, 2, 3):
            rows[3 + k][1:] = [a + (b - a) * k / 4 for a, b in zip(rows[3][1:], rows[7][1:])]
        return rows
    return make


def test_a30_growing_weeks_filled_in_on_a_line(tmp_path):
    make = weeks_filled_on_a_line(growing=True)
    assert sheets_reported(tmp_path, make) == 0
    assert find_averaged(in_memory(make(random.Random(1)))).exchanged_tally.skipped["ordered_series"] == 8


def test_a30_wandering_weeks_filled_in_on_a_line(tmp_path):
    assert sheets_reported(tmp_path, weeks_filled_on_a_line(growing=False)) == 50


def test_a31_one_large_column_beside_small_ones(tmp_path):
    def small(rng):
        return [[f"R{i}" for i in range(1, 9)]] + [
            [value(rng, 0, 0.5, 1) for _ in range(7)] + [value(rng, 500, 900, 1)] for _ in range(6)]

    def answers(rng):
        return [NAMES] + [[rng.randint(1, 5) for _ in range(5)] + [rng.randint(20000, 90000)] for _ in range(8)]
    assert sheets_reported(tmp_path, small) == 0
    assert sheets_reported(tmp_path, answers) == 0


def test_a32_a_planted_average_alone(tmp_path):
    for seed in range(50):
        report = find_averaged(in_memory(sheet_rows(a1_data(rows=6, seed=seed))))
        assert list(report) == []


@pytest.mark.parametrize("low, high", [("2.5% {}", "97.5% {}"), ("Lower {}", "Upper {}")])
def test_a33_limits_and_estimates_by_outcome(tmp_path, low, high):
    def make(rng):
        rows = [[form.format(name) for form in (low, "{}", high) for name in ("Tea", "Shade")]]
        for _ in range(6):
            middles, halves = [rng.randrange(300, 900) for _ in "ab"], [rng.randrange(20, 90) for _ in "ab"]
            rows.append([(m + k * h) / 100 for k in (-1, 0, 1) for m, h in zip(middles, halves)])
        return rows
    assert sheets_reported(tmp_path, make) == 0
    tally = find_averaged(in_memory(make(random.Random(1)))).tally
    assert tally.skipped["labelled"] == (2 if "%" in low else 6) and tally.tested == 6 - tally.skipped["labelled"]


def test_a34_rounded_averages_and_full_copies_at_the_right(tmp_path):
    def make(rng):
        rows = [["Tea 1", "Tea 2", "Tea", "Shade 1", "Shade 2", "Shade", "Tea", "Shade"]]
        for _ in range(6):
            a, b, c, d = (value(rng) for _ in range(4))
            first, second = (a + b) / 2, (c + d) / 2
            rows.append([a, b, round(first, 1), c, d, round(second, 1), first, second])
        return rows
    assert sheets_reported(tmp_path, make) == 0


def overlapping(rng, rows, decimals=3, average_decimals=4):
    """Six columns; 4, 5 and 6 are the averages of 1 and 2, 2 and 3, 1 and 3."""
    data = []
    for _ in range(rows):
        a, b, c = (value(rng, 1, 10, decimals) for _ in range(3))
        data.append([a, b, c] + [round((x + y) / 2, average_decimals) for x, y in ((a, b), (b, c), (a, c))])
    return data


def found(report):
    return [(hit.column, hit.averaged) for hit in report]


TEA = [f"Tea {i}" for i in range(1, 7)]
A35_RESULTS = [("D3:D8", ("A3:A8", "B3:B8")), ("E3:E8", ("B3:B8", "C3:C8")), ("F3:F8", ("A3:A8", "C3:C8"))]


def test_a35_averages_that_share_their_sources(tmp_path):
    report = find_averaged(saved(tmp_path, sheet_rows(overlapping(random.Random(61), 6), TEA)))
    assert found(report) == A35_RESULTS
    assert all((hit.matched, hit.counted) == (6, 6) for hit in report)


@pytest.mark.parametrize("times", ["text", "numbers"])
def test_a36_group_names_directly_above_the_numbers(tmp_path, times):
    rng = random.Random(62)
    rows = [[None, "Tea"] + [None] * 5 + ["Shade"]]
    for i, row in enumerate(overlapping(rng, 6)):
        time_label = f"Week {i}" if times == "text" else [0, 1, 2, 5, 9, 14][i]
        rows.append([time_label] + row + [value(rng, 1, 10, 3) for _ in range(6)])
    report = find_averaged(saved(tmp_path, rows))
    assert found(report) == [("E2:E7", ("B2:B7", "C2:C7")), ("F2:F7", ("C2:C7", "D2:D7")), ("G2:G7", ("B2:B7", "D2:D7"))]


def test_a37_an_average_built_from_another_average(tmp_path):
    data = readings(63, 6, 6, 3)
    for row in data:
        row[4] = round((row[1] + row[2]) / 2, 4)
        row[5] = round((row[3] + row[4]) / 2, 5)
    report = find_averaged(saved(tmp_path, sheet_rows(data, TEA)))
    assert found(report) == [("E3:E8", ("B3:B8", "C3:C8")), ("F3:F8", ("D3:D8", "E3:E8"))]


def test_a38_four_averages_of_their_own_three_repeats(tmp_path):
    data = [row + [round(sum(row[i:i + 3]) / 3, 4) for i in (0, 3, 6, 9)] for row in readings(64, 6, 12, 3)]
    report = find_averaged(saved(tmp_path, sheet_rows(data, [f"R{i}" for i in range(1, 17)])))
    assert separate(report, 4) and report.tally.tested == 12


def test_a39_rows_that_average_the_two_below_them(tmp_path):
    data = readings(65, 8, 6, 3)
    for r in (1, 5):
        data[r] = [round((a + b) / 2, 4) for a, b in zip(data[r + 1], data[r + 2])]
    rows = [["Plot"] + NAMES] + [[f"Row {i}"] + row for i, row in enumerate(data)]
    assert separate(find_averaged(saved(tmp_path, rows)), 2, exchanged=True)


def test_a40_a_mean_of_means(tmp_path):
    def make(rng):
        data = []
        for _ in range(6):
            a, b, c, d = (value(rng, 1, 10, 3) for _ in range(4))
            first, second = (a + b) / 2, (c + d) / 2
            data.append([a, b, first, c, d, second, (first + second) / 2])
        return sheet_rows(data, [f"R{i}" for i in range(1, 8)])
    assert sheets_reported(tmp_path, make) == 0
    assert separate(find_averaged(in_memory(make(random.Random(1)))), 3)


def test_a41_one_average_alone(tmp_path):
    data = readings(66, 6, 6, 3)
    for row in data:
        row[3] = round((row[0] + row[4]) / 2, 4)
    assert separate(find_averaged(saved(tmp_path, sheet_rows(data, TEA))))


def test_a42_averages_rounded_to_eight_decimals(tmp_path):
    data = overlapping(random.Random(67), 6, 8, 8)
    assert found(find_averaged(saved(tmp_path, sheet_rows(data, TEA)))) == A35_RESULTS


def test_a43_averages_off_in_the_eighth_decimal(tmp_path):
    data = [row[:3] + [round(v + 3e-8, 8) for v in row[3:]] for row in overlapping(random.Random(67), 6, 8, 8)]
    assert separate(find_averaged(saved(tmp_path, sheet_rows(data, TEA))), 0)


def test_a44_limits_named_xmin_and_xmax(tmp_path):
    rng = random.Random(68)
    data = []
    for _ in range(6):
        low, high, other, ymin, ymax = (value(rng, 1, 10, 3) for _ in range(5))
        data.append([(low + high) / 2, low, high, ymin, ymax, other, (low + other) / 2])
    report = find_averaged(saved(tmp_path, [["x", "xmin", "xmax", "ymin", "ymax", "R1", "R2"]] + data))
    assert list(report) == []
    assert report.tally.skipped["labelled"] == 6  # the four limits, x and R2
    assert report.tally.skipped["separate_averages"] == 0


def test_a45_three_thousand_rows(tmp_path):
    sheet = in_memory([[f"R{i}" for i in range(1, 25)]] + readings(69, 3000, 24, 3))
    start = time.perf_counter()
    report = find_averaged(sheet)
    taken = time.perf_counter() - start
    assert list(report) == [] and report.tally.tested == 24
    assert taken < 60


def test_an_average_exactly_at_the_edge_of_the_tolerance(tmp_path):
    """Large whole numbers whose averages end in .5 and are typed rounded up: half a unit away in every row."""
    for seed in range(60):
        rng = random.Random(seed)
        data = []
        for _ in range(4):
            a = rng.randrange(10 ** 9, 9 * 10 ** 9)
            b, c = (a + 2 * rng.randrange(10 ** 8) + 1 for _ in range(2))
            data.append([a, b, c, (a + b + 1) // 2, (b + a + 2 * c) // 4 + 7, (a + c + 1) // 2])
        report = find_averaged(in_memory(sheet_rows(data, TEA)))
        assert [(hit.column, hit.matched) for hit in report] == [("D3:D6", 4), ("F3:F6", 4)]


def test_a47_heights_beside_heights_divided_by_the_first_week(tmp_path):
    def make(rng):
        heights = [[rng.randint(41, 56) for _ in range(10)]]
        for _ in range(9):
            heights.append([min(56, max(41, h + rng.choice((-1, 0, 1, 1)))) for h in heights[-1]])
        for week, sources in ((4, (1, 2, 6)), (8, (2, 5, 7))):
            heights[week] = [round(sum(heights[s][p] for s in sources) / 3) for p in range(10)]
        names = [f"Plant {i}" for i in range(1, 11)]
        return [["Week"] + names + [f"{name} part" for name in names]] + [
            [f"Week {i}"] + row + [h / first for h, first in zip(row, heights[0])] for i, row in enumerate(heights, 1)]
    assert sheets_reported(tmp_path, make) == 0


def test_a48_small_multiples_of_a_unit(tmp_path):
    def make(rng):
        units = [round(rng.uniform(0.02, 0.09), 7) for _ in range(6)]
        times = [[rng.randint(0, 3) for _ in range(6)] for _ in range(12)]
        for column in range(6):
            if column < 4:  # sources 2, 3, 7 and 7, 10, 11 average to a whole multiple
                triple = rng.choice([(0, 1, 2), (1, 2, 3), (0, 3, 3), (0, 0, 3)])
                other = rng.choice([t for t in ((0, 1, 2), (1, 2, 3), (0, 3, 3), (0, 0, 3)) if triple[2] in t])
                rest = list(other)
                rest.remove(triple[2])
            else:
                triple, rest = (1, 1, 1), [1, 1]
            times[2][column], times[3][column], times[7][column] = triple
            times[10][column], times[11][column] = rest
            times[5][column], times[9][column] = sum(triple) // 3, (triple[2] + sum(rest)) // 3
        return [["Plot"] + NAMES] + [[f"Plot {i}"] + [n * unit for n, unit in zip(row, units)]
                                     for i, row in enumerate(times, 1)]
    assert sheets_reported(tmp_path, make) == 0


@pytest.mark.parametrize("values, chance", [
    ((24.0, 22.0, 26.0), Fraction(1, 2)),  # in steps of 2
    ((24 / 7, 22 / 7, 26 / 7), Fraction(1, 2)),  # in steps of 2/7 the same three values are 12, 11 and 13
    ((0.071875 * 2, 0.0, 0.071875 * 3, 0.071875 * 3), Fraction(1, 3)),
    ((1.0, 1 / 3, 5 / 3), Fraction(1, 4)),
    ((5.0, -5.0, 5.0, 15.0), Fraction(1, 4)),
    ((2.0, 2.0, 2.0 + 1e-9), Fraction(1)),
])
def test_whole_multiples_of_one_unit(values, chance):
    assert _whole_multiples_chance([Fraction(repr(v)) for v in values]) == chance


def test_the_chance_of_a_row_is_the_larger_of_the_two():
    def chance(limit, *cells):
        return _chance([(limit, cells)], counted=1, tried=1, work=_Work())
    # 2.5, 2.6, 2.75 in hundredths, typed to one decimal: 0.1 / 0.25 from the typed value, 1/5 from the steps of 0.05
    assert chance(5, 260, 250, 275) == Fraction(2, 5)
    # the same values with a tolerance of half a hundredth: 1/25 from the typed value, 1/5 from the steps
    assert chance(Fraction(1, 2), 260, 250, 275) == Fraction(1, 5)


def test_limits_of_whole_multiples_of_one_unit():
    assert _whole_multiples_chance([Fraction(60), Fraction(61)]) == 1  # a step of 1/60
    assert _whole_multiples_chance([Fraction(61), Fraction(62)]) is None  # a step of 1/61
    assert _whole_multiples_chance([Fraction(1), Fraction(1000)]) == Fraction(1, 999)
    assert _whole_multiples_chance([Fraction(1), Fraction(1001)]) is None
    assert _whole_multiples_chance([Fraction(1), 3 + Fraction(29, 10 ** 8)]) == Fraction(1, 2)  # within one part in 10**7
    assert _whole_multiples_chance([Fraction(1), 3 + Fraction(31, 10 ** 8)]) is None
    assert _whole_multiples_chance([Fraction(0), Fraction(0)]) is None


def test_a_sheet_past_the_work_limit_is_not_tested(monkeypatch):
    sheet = in_memory(sheet_rows(overlapping(random.Random(61), 6), TEA))
    monkeypatch.setattr("data_check.grid._S1_MAX_WORK", 10)
    report = find_averaged(sheet)
    assert list(report) == [] and report.tally.tested == 0
    assert report.tally.skipped["too_large"] == 6


def test_a_long_sheet_of_nearly_equal_columns_ends_in_time(tmp_path):
    """The slowest layout: 24 probes that read almost the same, so most choices agree with most rows."""
    rng = random.Random(71)
    data = []
    for _ in range(40000):
        level = rng.uniform(10, 30)
        data.append([round(level + rng.gauss(0, 0.03), 1) for _ in range(24)])
    sheet = in_memory([[f"Probe {i}" for i in range(1, 25)]] + data)
    start = time.perf_counter()
    report = find_averaged(sheet)
    assert time.perf_counter() - start < 60
    assert list(report) == []
    assert report.tally.tested + report.tally.skipped["too_large"] == 24


def test_a_long_sheet_with_many_zeros_and_blanks_is_tested(tmp_path):
    rng = random.Random(72)
    data = [[rng.choice([0, 0, None, round(rng.uniform(1, 10), 4)]) for _ in range(20)] for _ in range(20000)]
    for row in data:
        a, b, c = (row[i] or 0 for i in range(3))
        row[:6] = a, b, c, (a + b) / 2, (b + c) / 2, (a + c) / 2
    sheet = in_memory([[f"R{i}" for i in range(1, 21)]] + data)
    start = time.perf_counter()
    report = find_averaged(sheet)
    assert time.perf_counter() - start < 60
    assert report.tally.tested == 20
    assert [hit.column for hit in report] == ["D2:D20001", "E2:E20001", "F2:F20001"]


def test_the_quick_look_leaves_out_no_average(tmp_path):
    """On long sheets a first look at some rows rules choices out; a fifth of the rows may miss, all at the top."""
    data = overlapping(random.Random(70), 200)
    for row in data[:40]:
        row[3:] = [v + 1 for v in row[3:]]
    for row in data[40:60]:  # rows with equal sources do not count
        row[1] = row[2] = row[0]
        row[3:] = [v + 1 for v in row[3:]]
    hits = find_averaged(in_memory(sheet_rows(data, TEA)))
    assert [(hit.matched, hit.counted) for hit in hits] == []
    for row in data[:4]:
        row[3:] = [v - 1 for v in row[3:]]
    hits = find_averaged(in_memory(sheet_rows(data, TEA)))
    assert [(hit.matched, hit.counted) for hit in hits] == [(144, 180)] * 3


def test_ad_rows_of_running_numbers(tmp_path):
    def make(rng):
        rows = [["Row"] + [f"Cup {i}" for i in range(1, 16)]]
        for first in (145, 160, 175, 190, 205):
            rows.append(["Height"] + [value(rng) for _ in range(15)])
            rows.append(["Pot number"] + list(range(first, first + 15)))
        return rows
    assert sheets_reported(tmp_path, make) == 0
    tally = find_averaged(in_memory(make(random.Random(1)))).exchanged_tally
    assert (tally.tested, tally.skipped["running_numbers"]) == (5, 5)


def test_ad_a_running_number_column_beside_averages(tmp_path):
    data = [row + [i] for i, row in enumerate(overlapping(random.Random(95), 6), 1)]
    report = find_averaged(saved(tmp_path, sheet_rows(data, TEA + ["Pot number"])))
    assert found(report) == A35_RESULTS
    assert (report.tally.tested, report.tally.skipped["running_numbers"]) == (6, 1)
    # it is not among the choices tried: the chances are those of the sheet without it
    alone = find_averaged(saved(tmp_path, sheet_rows([row[:6] for row in data], TEA)))
    assert [hit.chance for hit in report] == [hit.chance for hit in alone]


def test_ad_a_labelled_running_number_column_is_no_source(tmp_path):
    """Every average of 1 and 2 would otherwise also be one of a column headed with a summary word."""
    data = [[round(2 * v - i, 3), i, v] for i, v in enumerate((6.131, 9.317, 7.723, 8.459, 9.871, 7.037), 1)]
    rng = random.Random(96)
    data = [row + [value(rng, 1, 10, 3) for _ in range(3)] for row in data]
    tally = find_averaged(saved(tmp_path, sheet_rows(data, ["R1", "Total", "R3", "R4", "R5", "R6"]))).tally
    assert (tally.tested, tally.skipped["labelled"], tally.skipped["running_numbers"]) == (5, 1, 0)


def test_ad_a_constant_column_is_not_running(tmp_path):
    data = [row + [4] for row in overlapping(random.Random(95), 6)]
    report = find_averaged(saved(tmp_path, sheet_rows(data, TEA + ["Plot"])))
    assert report.tally.skipped["running_numbers"] == 0 and len(report) == 3


def stacked(first, second, header, gap=1):
    return [["Tea"], header] + first + [[]] * gap + second


def test_h1_a_second_block_takes_the_header_of_the_block_above(tmp_path):
    rng = random.Random(81)
    first, second = readings(82, 5, 6, 3), overlapping(rng, 6)
    report = find_averaged(saved(tmp_path, stacked(first, second, TEA)))
    assert [hit.column for hit in report] == ["D9:D14", "E9:E14", "F9:F14"]
    assert report.tally.tested == 12 and report.tally.skipped["numeric_headers"] == 0
    # its words count for the second block too
    report = find_averaged(saved(tmp_path, stacked(first, second, TEA[:5] + ["Mean"])))
    assert report.tally.skipped["labelled"] == 2
    # and a third block takes them from the second
    report = find_averaged(saved(tmp_path, stacked(first, second + [[]] + first, TEA[:5] + ["Mean"])))
    assert report.tally.skipped["labelled"] == 3


def test_h1_when_the_last_row_above_is_mostly_blank(tmp_path):
    first = readings(82, 5, 6, 3)
    first[-1] = [None, None, None, None, 2.417, 6.338]
    rows = stacked(first, overlapping(random.Random(81), 6), TEA[:5] + ["Mean"], gap=3)
    assert find_averaged(saved(tmp_path, rows)).tally.skipped["labelled"] == 2


@pytest.mark.parametrize("own_name, labelled", [(None, 12), ("Shade", 6)])
def test_h1_group_names_without_a_header_row(tmp_path, own_name, labelled):
    """Names directly above the first block hold for the second, unless the second has its own."""
    names = ["Tea pooled"] + [None] * 5
    between = [[own_name] + [None] * 5] if own_name else [[]]
    rows = [names] + readings(82, 5, 6, 3) + between + overlapping(random.Random(81), 6)
    report = find_averaged(saved(tmp_path, rows))
    assert report.tally.skipped["labelled"] == labelled
    assert len(report) == (3 if own_name else 0)


def test_h1_a_block_with_other_columns_gives_no_header(tmp_path):
    first = [row + [v] for row, v in zip(readings(82, 5, 6, 3), (1.5, 2.5, 7.5, 3.5, 9.5))]
    report = find_averaged(saved(tmp_path, stacked(first, overlapping(random.Random(81), 6), TEA + ["Mean"])))
    assert len(report) == 3
    assert report.tally.skipped["labelled"] == 1 and report.tally.skipped["numeric_headers"] == 0


def test_h1_for_groups_of_three(tmp_path):
    groups = side_by_side(groups_of_three(random.Random(83), 24, 12), per_row=2)
    rows = [["mean", "upper", "lower", "R1", "R2", "R3"]] + groups[:6] + [[]] + groups[6:]
    counts = count_triples(saved(tmp_path, rows))
    assert (counts.tested, counts.skipped["labelled"], counts.skipped["header_row"]) == (12, 12, 0)


def test_h2_a_first_row_of_equal_values_is_data(tmp_path):
    data = [[0] * 6] + overlapping(random.Random(84), 6)
    report = find_averaged(saved(tmp_path, sheet_rows(data, TEA)))
    assert [hit.column for hit in report] == ["D3:D9", "E3:E9", "F3:F9"]
    assert report.tally.skipped["numeric_headers"] == 0


@pytest.mark.parametrize("word", ["SD1", "SD_1", "log2"])
def test_h3_summary_words_are_runs_of_letters(tmp_path, word):
    report = find_averaged(saved(tmp_path, sheet_rows(readings(88, 6, 6, 3), TEA[:5] + [word])))
    assert report.tally.skipped["labelled"] == 1
    groups = side_by_side(groups_of_three(random.Random(89), 8, 4), per_row=2)
    assert count_triples(saved(tmp_path, [R9[:5] + [word]] + groups)).skipped["labelled"] == 4


def test_three_different_values_are_too_few(tmp_path):
    def data(extra):
        rng, rows = random.Random(85), []
        for middle in (5.123, 6.234, 7.345) * 3:
            step, other = round(rng.uniform(0.5, 3), 3), value(rng, 1, 10, 3)
            rows.append([round(middle - step, 3), round(middle + step, 3), other, middle, value(rng, 1, 10, 3), 0])
        for row in rows:
            row[5] = round((row[1] + row[2]) / 2, 4)
        return rows + extra
    assert separate(find_averaged(saved(tmp_path, sheet_rows(data([]), TEA))))  # column 6 alone is an average
    # a fourth value of column 4 in a row that does not count, because its sources are equal
    uncounted = [[3.217, 3.217, 8.114, 3.217, 1.936, 5.6655]]
    assert separate(find_averaged(saved(tmp_path, sheet_rows(data(uncounted), TEA))))
    # in a row that counts
    counting = [[3.217, 4.217, 8.114, 3.717, 1.936, 6.1655]]
    assert len(find_averaged(saved(tmp_path, sheet_rows(data(counting), TEA)))) == 2


def test_a_copy_of_the_average_is_not_a_source(tmp_path):
    data = [row + [row[3]] for row in overlapping(random.Random(86), 6)]
    report = find_averaged(saved(tmp_path, sheet_rows(data, TEA + ["Mean"])))
    assert found(report) == A35_RESULTS
    assert report.tally.skipped["labelled"] == 1  # the copy itself, and no average because of it


def test_rows_with_equal_sources_do_not_count(tmp_path):
    def with_equal(rows, equal, off):
        data = overlapping(random.Random(87), rows)
        for i in range(equal):
            data.append([2.5 + i] * 3 + [2.5 + i + off] * 3)
        return find_averaged(saved(tmp_path, sheet_rows(data, TEA)))
    assert [(hit.matched, hit.counted) for hit in with_equal(7, 3, off=1.25)] == [(7, 7)] * 3
    assert list(with_equal(3, 6, off=0)) == []  # only three rows count


def series_tally(tmp_path, rows):
    return find_averaged(saved(tmp_path, [NAMES[:5]] + rows)).tally.skipped["ordered_series"]


def test_limits_of_an_ordered_series(tmp_path):
    rising, falling = [1.1, 2.3, 3.2, 4.9, 5.4], [9.1, 7.7, 6.2, 3.3, 1.8]
    one_out, two_out, level = [1.1, 2.3, 9.9, 4.9, 5.4], [5.4, 1.2, 9.9, 0.3, 7.1], [1.1, 2.3, 2.3, 2.3, 5.4]
    assert series_tally(tmp_path, [rising, falling, one_out, rising, two_out]) == 5  # 4 of 5 rows
    assert series_tally(tmp_path, [rising, two_out, one_out, rising, two_out]) == 0
    assert series_tally(tmp_path, [rising, level, one_out, rising, two_out]) == 0


# ---------------------------------------------------------------------------------------------------------------
# Rule S2, tests T1 to T15


def test_t1_twenty_of_thirty(tmp_path):
    groups = groups_of_three(random.Random(31), 30, 20)
    counts = count_triples(saved(tmp_path, [R9] + side_by_side(groups)))
    assert (counts.tested, counts.even) == (30, 20)
    assert sum(counts.middle) == 20 and min(counts.middle) > 0
    assert outcome(counts) == "reported"


def test_t2_three_of_thirty(tmp_path):
    groups = groups_of_three(random.Random(32), 30, 3)
    counts = count_triples(saved(tmp_path, [R9] + side_by_side(groups)))
    assert (counts.tested, counts.even, outcome(counts)) == (30, 3, "not reported")


def test_t3_ten_groups(tmp_path):
    groups = groups_of_three(random.Random(33), 10, 10)
    counts = count_triples(saved(tmp_path, [R9[:6]] + side_by_side(groups, per_row=2)))
    assert (counts.tested, counts.even, outcome(counts)) == (10, 10, "not reported")


def test_t4_top_to_bottom(tmp_path):
    # a top-to-bottom group typed low, middle, high is one sequence and not tested, so the middle is first or last
    rng = random.Random(34)
    groups = groups_of_three(rng, 24, 16, positions=[rng.choice((0, 2)) for _ in range(16)])
    counts = count_triples(saved(tmp_path, top_to_bottom(groups)))
    assert (counts.tested, counts.even, outcome(counts)) == (24, 16, "reported")


def test_t5_labelled(tmp_path):
    groups = groups_of_three(random.Random(31), 30, 20)
    counts = count_triples(saved(tmp_path, [["mean", "upper", "lower"] * 3] + side_by_side(groups)))
    assert (counts.tested, counts.even) == (0, 0)
    assert counts.skipped["labelled"] == 30


def test_t6_three_equal_values(tmp_path):
    rng = random.Random(36)
    groups = [[cents(rng) / 100] * 3 for _ in range(30)]
    counts = count_triples(saved(tmp_path, [R9] + side_by_side(groups)))
    assert counts.tested == 0 and counts.skipped["all_equal"] == 30


def test_t7_whole_numbers(tmp_path):
    counts = count_triples(saved(tmp_path, [R9] + side_by_side([[3, 4, 5]] * 30)))
    assert counts.tested == 0 and counts.skipped["whole_numbers"] == 30


def test_t8_honest_groups(tmp_path):
    rng = random.Random(38)
    groups = []
    while len(groups) < 200:
        group = [rng.randrange(100, 201) for _ in range(3)]
        if len(set(group)) > 1 and any(v % 10 for v in group):  # each one meets the conditions for being tested
            groups.append([v / 100 for v in group])
    counts = count_triples(saved(tmp_path, [R9[:6]] + side_by_side(groups, per_row=2)))
    assert counts.tested >= 50
    assert Fraction(counts.even, counts.tested) < Fraction(1, 10)
    assert outcome(counts) == "not reported"


def test_t9_a_run_of_seven(tmp_path):
    counts = count_triples(saved(tmp_path, [[cents(random.Random(s)) / 100 for s in range(7)]]))
    assert counts.tested == 0


def test_t10_both_directions(tmp_path):
    rng = random.Random(40)
    groups = groups_of_three(rng, 12, 9) + groups_of_three(rng, 12, 9, positions=[rng.choice((0, 2)) for _ in range(9)])
    # side by side in columns A to F, top to bottom in columns H, J and L
    beside = side_by_side(groups[:12], per_row=2)
    down = top_to_bottom(groups[12:], per_strip=3)
    rows = []
    for r in range(max(len(beside), len(down))):
        left = beside[r] if r < len(beside) else []
        rows.append(left + [None] * (7 - len(left)) + (down[r] if r < len(down) else []))
    counts = count_triples(saved(tmp_path, rows))
    assert (counts.tested, counts.even, outcome(counts)) == (24, 18, "reported")


def repeat_repeat_average(rng):
    while True:
        a = cents(rng)
        b = a + rng.randrange(50, 600)
        if plain(b) and (a + b) % 20:
            return [a / 100, b / 100, (a + b) / 200]


def spread_around(rng, order):
    """A middle value and two others at the same distance, typed in the given order of -1, 0 and 1."""
    while True:
        v, d = cents(rng), rng.randrange(25, 600)
        if plain(v - d, v + d):
            return [(v + k * d) / 100 for k in order]


def test_t11_repeat_repeat_average(tmp_path):
    rng = random.Random(41)
    counts = count_triples(saved(tmp_path, side_by_side([repeat_repeat_average(rng) for _ in range(30)])))
    assert (counts.tested, counts.even, counts.middle) == (30, 30, (0, 0, 30))
    verdict = triples_verdict(counts)
    assert verdict.outcome == "fixed layout"
    assert [(b.cells, b.tested, b.even) for b in verdict.fixed] == [
        ("A1:C10", 10, 10), ("D1:F10", 10, 10), ("G1:I10", 10, 10)]
    assert verdict.totals.tested == 0


def test_t12_value_plus_and_minus(tmp_path):
    rng = random.Random(42)
    counts = count_triples(saved(tmp_path, side_by_side([spread_around(rng, (0, 1, -1)) for _ in range(30)])))
    assert (counts.tested, counts.even, counts.middle) == (30, 30, (30, 0, 0))
    assert outcome(counts) == "fixed layout"


def test_t13_three_quarters_in_one_position(tmp_path):
    groups = groups_of_three(random.Random(43), 30, 20, positions=[0] * 15 + [1, 2, 1, 2, 1])
    counts = count_triples(saved(tmp_path, [R9] + side_by_side(groups)))
    assert (counts.tested, counts.even, counts.middle) == (30, 20, (15, 3, 2))
    assert outcome(counts) == "reported"


def test_t14_an_axis_above_the_data(tmp_path):
    groups = groups_of_three(random.Random(44), 20, 0)
    axis = [0.25, 0.50, 0.75, 1.00, 1.25, 1.50]
    counts = count_triples(saved(tmp_path, [axis] + side_by_side(groups, per_row=2)))
    assert counts.skipped["one_sequence"] == 2
    assert counts.tested == 20


def test_ta_top_to_bottom_in_order_is_one_sequence(tmp_path):
    rng = random.Random(91)
    groups = [spread_around(rng, order) for order in ((-1, 0, 1), (1, 0, -1), (0, 1, -1), (-1, 1, 0))]
    counts = count_triples(saved(tmp_path, top_to_bottom(groups)))
    assert (counts.tested, counts.even, counts.middle) == (2, 2, (1, 0, 1))
    assert counts.skipped["one_sequence"] == 2


def test_tb_only_its_own_cells_keep_a_top_to_bottom_group_out(tmp_path):
    rows = [[7.11, 2.35, 9.47], [], [4.13], [8.29], [5.56]]
    assert count_triples(saved(tmp_path, rows)).tested == 2
    rows = [[7.11, 2.35, 9.47], [4.13, 8.89, 1.27], [5.56, 3.33, 9.91]]  # these three columns are also runs of three
    assert count_triples(saved(tmp_path, rows)).tested == 3


def test_tc_the_header_of_a_group_outside_any_block(tmp_path):
    group = [[None, None, v] for v in (4.13, 8.29, 5.56)]
    word, other = [None, None, "SD_1"], [None, None, "Shade"]
    for above, labelled in (([word], 1), ([word, [], [], []], 1), ([word, [], [], [], []], 0), ([word, other], 0),
                            ([["mean", None, None]], 0)):
        counts = count_triples(saved(tmp_path, above + group))
        assert (counts.skipped["labelled"], counts.tested) == (labelled, 1 - labelled)


def test_td_typed_zeros_add_no_decimals(tmp_path):
    for line, reason in (("3.0,1.10,2.2", "one_decimal"), ("3.00,1.00,7.00", "whole_numbers"),
                         ("5.110,5.310,5.490", "step_too_small"), ("5.110,8.870,5.300", "step_too_small")):
        typed = count_triples(read_file(write_text(tmp_path / "made_up.csv", line + "\n")).sheets[0])
        stored = count_triples(saved(tmp_path, [[float(v) for v in line.split(",")]]))
        assert typed == replace(stored, slots=()) and typed.skipped[reason] == 1


def test_te_the_counts_stay_full_beside_a_fixed_layout(tmp_path):
    rng = random.Random(92)
    mixed = groups_of_three(rng, 24, 16)
    rows = [repeat_repeat_average(rng) + group for group in mixed]
    counts = count_triples(saved(tmp_path, rows))
    verdict = triples_verdict(counts)
    assert verdict.outcome == "reported" and len(verdict.fixed) == 1
    assert counts.tested == 48 and counts.even == 40 and sum(counts.middle) == 40
    assert (verdict.totals.tested, verdict.totals.even) == (24, 16)  # what the decision was taken on


def test_h4_a_row_of_equal_numbers_is_not_a_header(tmp_path):
    data = [[7.11, 2.35, 9.47], [4.13, 8.89, 1.27], [5.56, 3.33, 9.91]]
    words = ["mean", "leaf", "leaf"]
    counts = count_triples(saved(tmp_path, [words, [], [0, 0, 0], []] + data))
    assert (counts.tested, counts.skipped["labelled"]) == (0, 3)
    # numbers that differ, or a text beside them, keep the row as the header
    for row in ([0, 0, 1], [0, 0, 0, "Shade"]):
        counts = count_triples(saved(tmp_path, [words, [], row, []] + data))
        assert (counts.tested, counts.skipped["labelled"]) == (3, 0)


def test_h4_for_averages(tmp_path):
    rows = [TEA[:5] + ["Mean"], [], [0] * 6] + [[]] + overlapping(random.Random(94), 6)
    report = find_averaged(saved(tmp_path, rows))
    assert report.tally.skipped["labelled"] == 1 and report.tally.skipped["numeric_headers"] == 0


def test_tg_a_top_to_bottom_group_that_reaches_into_a_header_row(tmp_path):
    group = [[1.11], [1.91], [1.51]]
    below = [[8, 2]] * 3
    counts = count_triples(saved(tmp_path, group + [[]] + below))
    assert (counts.tested, counts.skipped["header_row"]) == (0, 1)
    assert count_triples(saved(tmp_path, group)).tested == 1
    assert count_triples(saved(tmp_path, group + [[]] * 5 + below)).tested == 1  # too far above to be its header


def test_a_row_of_numbers_used_as_a_header_is_not_tested(tmp_path):
    groups = side_by_side(groups_of_three(random.Random(93), 8, 4), per_row=2)
    rows = [[7.11, 2.35, 9.47, 3.13, 8.89, 1.27], []] + groups
    counts = count_triples(saved(tmp_path, rows))
    assert (counts.tested, counts.skipped["header_row"]) == (8, 2)


def test_t15_one_decimal(tmp_path):
    groups = [[round(v * 10, 1) for v in g] for g in groups_of_three(random.Random(45), 30, 20)]
    counts = count_triples(saved(tmp_path, [R9] + side_by_side(groups)))
    assert counts.tested == 0 and counts.skipped["one_decimal"] == 30


def test_t16_weights_that_differ_in_the_last_digits(tmp_path):
    rng = random.Random(46)
    rows = []
    for _ in range(30):
        centre = rng.uniform(900, 1100)
        rows.append([round(centre + rng.uniform(-0.0005, 0.0005), 4) for _ in range(3)])
    counts = count_triples(saved(tmp_path, [R9[:3]] + rows))
    assert counts.tested == 0
    # a row that happens to be typed low, middle, high in equal steps is named as one sequence first
    assert counts.skipped["step_too_small"] >= 28
    assert counts.skipped["step_too_small"] + counts.skipped["one_sequence"] == 30


def test_t17_day_and_time_numbers(tmp_path):
    rng = random.Random(47)
    rows = [[round(day + rng.uniform(0.3, 0.5), 5) for _ in range(3)] for day in range(46000, 46030)]
    counts = count_triples(saved(tmp_path, [R9[:3]] + rows))
    assert counts.tested >= 20
    assert Fraction(counts.even, counts.tested) < Fraction(1, 10)
    assert outcome(counts) == "not reported"


def test_t18_two_fixed_layouts(tmp_path):
    rng = random.Random(48)
    first = [repeat_repeat_average(rng) for _ in range(12)]
    second = [spread_around(rng, (-1, 0, 1)) + spread_around(rng, (-1, 0, 1)) for _ in range(12)]
    verdict = triples_verdict(count_triples(saved(tmp_path, first + [[]] + second)))
    assert verdict.outcome == "fixed layout"
    assert [b.cells for b in verdict.fixed] == ["A1:C12", "A14:C25", "D14:F25"]
    assert verdict.totals.tested == 0


def test_t19_float_noise(tmp_path):
    rng = random.Random(49)
    assert [float(f"{x - 0.000137:.6g}") for x in (2.4, 2.65, 2.15)] == [2.39986, 2.64986, 2.14986]
    groups = []
    for _ in range(30):
        middle, step = rng.randrange(180, 330), rng.choice((25, 5))
        ends = [middle - step, middle + step]
        rng.shuffle(ends)
        ends.insert(rng.randrange(3), middle)
        groups.append([float(f"{v / 100 - 0.000137:.6g}") for v in ends])
    counts = count_triples(saved(tmp_path, [R9] + side_by_side(groups)))
    assert (counts.tested, counts.even, outcome(counts)) == (30, 30, "reported")


def test_t20_large_values(tmp_path):
    rng = random.Random(50)
    groups = []
    while len(groups) < 30:
        middle = 500000 + rng.randrange(-900, 900)
        if not plain(middle):
            continue
        ends = [middle - 1250, middle + 1250 + (0 if len(groups) < 20 else rng.randrange(11, 99) * 10)]
        rng.shuffle(ends)
        ends.insert(rng.randrange(3), middle)
        groups.append([v / 100 for v in ends])
    rng.shuffle(groups)
    counts = count_triples(saved(tmp_path, [R9] + side_by_side(groups)))
    assert (counts.tested, counts.even, outcome(counts)) == (30, 20, "reported")


def test_t21_two_fixed_layouts_side_by_side(tmp_path):
    rng = random.Random(51)
    rows = [repeat_repeat_average(rng) + spread_around(rng, (0, 1, -1)) for _ in range(15)]
    counts = count_triples(saved(tmp_path, rows))
    assert (counts.tested, counts.even) == (30, 30)
    verdict = triples_verdict(counts)
    assert verdict.outcome == "fixed layout"
    assert [slot.cells for slot in verdict.fixed] == ["A1:C15", "D1:F15"]
    assert verdict.totals.tested == 0


def test_top_to_bottom_groups_of_the_same_rows_are_a_slot(tmp_path):
    rng = random.Random(52)
    groups = ([repeat_repeat_average(rng) for _ in range(12)] + [spread_around(rng, (0, 1, -1)) for _ in range(12)])
    verdict = triples_verdict(count_triples(saved(tmp_path, top_to_bottom(groups))))
    assert verdict.outcome == "fixed layout"
    assert [slot.cells for slot in verdict.fixed] == ["A1:K3", "A5:K7", "A9:K11", "A13:K15"]


# ---------------------------------------------------------------------------------------------------------------
# the verdict, and details the two tables leave open


def even_at(tmp_path, *group):
    counts = count_triples(saved(tmp_path, [[*group, 1.11, 7.77, 2.22]]))
    return counts.tested, counts.even


def test_limits_of_evenly_spaced_and_of_the_step(tmp_path):
    # the other three values of the run (1.11, 7.77, 2.22) are always tested and never evenly spaced
    assert even_at(tmp_path, 5.11, 5.31, 5.52) == (2, 1)  # low + high is one unit from twice the middle
    assert even_at(tmp_path, 5.11, 5.31, 5.53) == (2, 0)  # two units
    assert even_at(tmp_path, 5.11, 5.31, 5.51) == (2, 1)  # half the distance is exactly 20 units
    assert even_at(tmp_path, 5.11, 5.31, 5.49) == (1, 0)  # 19 units: not tested
    assert even_at(tmp_path, 5.1, 5.31, 5.52) == (1, 0)  # the coarsest value has one decimal, so a unit is 0.1


def counts_of(tested, even, middle, slots=()):
    return replace(total_triples([]), tested=tested, even=even, middle=middle, slots=tuple(slots))


def test_verdict_at_its_limits_and_with_other_parameters():
    assert outcome(counts_of(20, 8, (7, 1, 0))) == "reported"  # 40% even, 87.5% in one position
    assert outcome(counts_of(19, 19, (7, 6, 6))) == "not reported"
    assert outcome(counts_of(100, 39, (13, 13, 13))) == "not reported"
    assert outcome(counts_of(30, 20, (18, 1, 1))) == "fixed layout"  # exactly 90%
    assert outcome(counts_of(0, 0, (0, 0, 0))) == "not reported"
    strict = TripleParams(min_groups=50)
    verdict = triples_verdict(counts_of(30, 20, (7, 7, 6)), strict)
    assert verdict.outcome == "not reported" and verdict.params == strict


def test_a_fixed_slot_leaves_the_totals_and_a_small_one_stays():
    fixed = SlotCounts("Plants", "A1:C12", 12, 10, (9, 1, 0))
    small = SlotCounts("Plants", "A20:C23", 4, 4, (4, 0, 0))
    verdict = triples_verdict(counts_of(42, 30, (17, 7, 6), [fixed, small]))
    assert verdict.outcome == "reported" and verdict.fixed == (fixed,)
    assert (verdict.totals.tested, verdict.totals.even, verdict.totals.middle) == (30, 20, (8, 6, 6))


def test_totals_over_sheets():
    block = SlotCounts("Plants", "A1:C12", 12, 10, (9, 1, 0))
    total = total_triples([counts_of(10, 5, (1, 2, 2)), counts_of(15, 7, (3, 3, 1), [block])])
    assert (total.tested, total.even, total.middle, total.slots) == (25, 12, (4, 5, 3), (block,))


def test_a_formula_cell_is_not_a_number(tmp_path):
    data = a1_data()
    rows = sheet_rows(data)
    for r, row in enumerate(rows[2:], 3):
        row[2] = f"=AVERAGE(A{r},E{r})"
    assert list(find_averaged(saved(tmp_path, rows))) == []
    groups = groups_of_three(random.Random(31), 30, 20)
    rows = side_by_side(groups, per_row=1)
    for r, row in enumerate(rows, 1):
        row[2] = f"=A{r}+B{r}"
    assert count_triples(saved(tmp_path, rows)).tested == 0


def test_summary_word_in_a_group_label_or_row_label(tmp_path):
    report = find_averaged(saved(tmp_path, sheet_rows(a1_data(), label="Shade, pooled")))
    assert list(report) == [] and report.tally.skipped["labelled"] == 6
    groups = groups_of_three(random.Random(31), 30, 20)
    rows = [["Fold change"] + row for row in side_by_side(groups)]
    counts = count_triples(saved(tmp_path, rows))
    assert counts.tested == 0 and counts.skipped["labelled"] == 30
