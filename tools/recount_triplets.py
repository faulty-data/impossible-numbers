"""Second, separate count of groups of three in a perfect line, written apart from the package's own count.

Usage: python tools/recount_triplets.py FILE [FILE ...]

Prints for each file: groups of three tested, evenly spaced ones among them, and how many of the evenly spaced
ones have their middle value typed first, second and third. Groups in a
fixed layout are counted too: the rule leaves them out only when it decides whether to report a file.
It shares only the file reader with the package, so that both counts see the same cells.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_check.reader import read_file  # noqa: E402

SUMMARY_WORDS = set("""mean average avg sem se sd std median sum total ratio fold normalised normalized percent
relative pooled fit predicted log delta difference change corrected ci upper lower low high min max error
bound""".split())
RUN_LENGTHS = (3, 6, 9, 12, 15, 18)
MAX_DECIMALS = 6
HEADER_REACH = 4
MIN_STEP_UNITS = 20
LINE_TOLERANCE_UNITS = Fraction(3, 2)


@dataclass(frozen=True)
class Count:
    tested: int = 0
    even: int = 0
    middle: tuple = (0, 0, 0)

    def __add__(self, other):
        return Count(self.tested + other.tested, self.even + other.even,
                     tuple(a + b for a, b in zip(self.middle, other.middle)))


@dataclass(frozen=True)
class Block:
    top: int
    bottom: int
    header: int | None


def has_summary_word(text: str) -> bool:
    """Words are runs of letters, so "SD1" holds the word SD."""
    return any(word in SUMMARY_WORDS for word in re.findall(r"[^\W\d_]+", text.lower()))


def decimals(value) -> int:
    """Decimals of the shortest exact form, at most 6: 2.50 has one."""
    sign, digits, exponent = value.as_tuple()
    digits = list(digits)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exponent += 1
    if digits == [0]:
        return 0
    return min(MAX_DECIMALS, max(0, -exponent))


def is_number(grid, r, c) -> bool:
    return 0 <= r < len(grid) and 0 <= c < len(grid[r]) and grid[r][c].kind == "number"


def text_at(grid, r, c) -> str | None:
    return grid[r][c].text if grid[r][c].kind == "text" else None


def find_blocks(grid) -> list:
    """Runs of 3 or more rows with at least 2 numbers each, and the header row of each run."""
    spans = []
    top = None
    for r in range(len(grid) + 1):
        full = r < len(grid) and sum(cell.kind == "number" for cell in grid[r]) >= 2
        if full and top is None:
            top = r
        elif not full and top is not None:
            if r - top >= 3:
                spans.append((top, r - 1))
            top = None
    blocks = []
    for top, bottom in spans:
        previous = blocks[-1] if blocks else None
        blocks.append(Block(top, bottom, find_header(grid, top, bottom, previous)))
    return blocks


def number_columns(grid, top, bottom) -> list:
    return [c for c in range(len(grid[top])) if any(grid[r][c].kind == "number" for r in range(top, bottom + 1))]


def find_header(grid, top, bottom, previous) -> int | None:
    """The nearest row above that can be a header. A data row never is, but a block with the same columns lends its."""
    columns = number_columns(grid, top, bottom)
    for r in range(top - 1, max(-1, top - 1 - HEADER_REACH), -1):
        if previous is not None and r == previous.bottom:
            same = number_columns(grid, previous.top, previous.bottom) == columns
            return previous.header if same else None
        filled = sum(grid[r][c].kind in ("text", "number") for c in columns)
        if 2 * filled >= len(columns) and not equal_numbers(grid[r]):
            return r
    return None


def equal_numbers(cells) -> bool:
    """Two or more numbers, all the same, and no text: such a row is not a header."""
    numbers = [c.value for c in cells if c.kind == "number"]
    return len(numbers) >= 2 and len(set(numbers)) == 1 and all(c.kind != "text" for c in cells)


def labels_of(grid, block, positions) -> list:
    """Column headers, group labels and row labels of a group of three."""
    found = []
    for r in {r for r, _ in positions}:
        found.append(next((cell.text for cell in grid[r] if cell.kind == "text"), None))
    if block is not None and block.header is not None:
        for c in {c for _, c in positions}:
            found.append(text_at(grid, block.header, c))
            if block.header > 0:
                left = (text_at(grid, block.header - 1, k) for k in range(c, -1, -1))
                found.append(next((text for text in left if text is not None), None))
    if block is None and len({c for _, c in positions}) == 1:
        top, c = positions[0]  # not wholly inside one block: the nearest text above it in its column
        above = (text_at(grid, r, c) for r in range(top - 1, max(-1, top - 1 - HEADER_REACH), -1))
        found.append(next((text for text in above if text is not None), None))
    return [text for text in found if text is not None]


def is_sequence(values) -> bool:
    """One arithmetic sequence from end to end, by the exact stored values."""
    steps = {b - a for a, b in zip(values, values[1:])}
    return len(steps) == 1 and steps != {0}


def find_groups(grid) -> list:
    """Every group of three as (kind, three cell positions, the values of the whole run it was cut from)."""
    groups = []
    taken = set()
    for r, row in enumerate(grid):
        c = 0
        while c < len(row):
            if row[c].kind != "number":
                c += 1
                continue
            start = c
            while is_number(grid, r, c):
                c += 1
            if c - start in RUN_LENGTHS:
                run = [Fraction(row[k].value) for k in range(start, c)]
                for k in range(start, c, 3):
                    cells = ((r, k), (r, k + 1), (r, k + 2))
                    groups.append(("across", cells, run))
                    taken.update(cells)
    for c in range(len(grid[0]) if grid else 0):
        r = 0
        while r < len(grid):
            if not is_number(grid, r, c):
                r += 1
                continue
            start = r
            while is_number(grid, r, c):
                r += 1
            cells = tuple((k, c) for k in range(start, r))
            if len(cells) == 3 and not taken.intersection(cells):
                groups.append(("down", cells, [Fraction(grid[k][c].value) for k, _ in cells]))
    return groups


def measure(cells) -> tuple | None:
    """None when the three values are not tested, else (evenly spaced, position of the middle value)."""
    places = [decimals(cell.value) for cell in cells]
    values = [Fraction(cell.value) for cell in cells]
    if all(v.denominator == 1 for v in values) or max(places) < 2 or len(set(values)) == 1:
        return None
    order = sorted(range(3), key=lambda i: values[i])
    low, middle, high = (values[i] for i in order)
    unit = Fraction(1, 10 ** min(places))
    if (high - low) / 2 < MIN_STEP_UNITS * unit:
        return None
    return abs(low + high - 2 * middle) <= LINE_TOLERANCE_UNITS * unit, order[1]


def count_grid(grid) -> Count:
    blocks = find_blocks(grid)
    in_block = {r: block for block in blocks for r in range(block.top, block.bottom + 1)}
    header_rows = {block.header for block in blocks if block.header is not None}
    total = Count()
    for _, cells, run in find_groups(grid):
        rows = [r for r, _ in cells]
        if header_rows.intersection(rows) or is_sequence(run):
            continue
        touched = [in_block.get(r) for r in rows]
        block = touched[0] if all(b is touched[0] for b in touched) else None  # only when wholly inside one block
        if any(has_summary_word(text) for text in labels_of(grid, block, cells)):
            continue
        result = measure([grid[r][c] for r, c in cells])
        if result is None:
            continue
        even, where = result
        total += Count(1, int(even), tuple(int(even and where == p) for p in range(3)))
    return total


def count_file(path) -> Count | None:
    """The counts of all sheets together, or None when the file cannot be read."""
    read = read_file(path)
    if read.skipped is not None:
        return None
    total = Count()
    for sheet in read.sheets:
        total += count_grid(sheet.grid)
    return total


def main(arguments) -> int:
    if not arguments:
        print("usage: python tools/recount_triplets.py FILE [FILE ...]", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    status = 0
    for path in arguments:
        count = count_file(path)
        if count is None:
            print(f"{path}\tnot read")
            status = 1
        else:
            print(f"{path}\ttested {count.tested}\teven {count.even}\tmiddle {'/'.join(map(str, count.middle))}")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
