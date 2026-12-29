"""Small made-up tables for the tests of the comparing rules."""
from data_check.reader import read_file

from tests.data_check.builders import write_text


def csv_file(folder, columns: dict, name: str = "t.csv"):
    """Write {heading: [values]} as a CSV. A value of None is an empty field; shorter columns end in empty fields."""
    heads = list(columns)
    length = max(len(v) for v in columns.values())
    lines = [",".join(heads)]
    for i in range(length):
        row = []
        for h in heads:
            v = columns[h][i] if i < len(columns[h]) else None
            row.append("" if v is None else str(v))
        lines.append(",".join(row))
    return write_text(folder / name, "\n".join(lines) + "\n")


def read_columns(folder, columns: dict, name: str = "t.csv"):
    return read_file(csv_file(folder, columns, name))


def series_of(folder, values, heading: str = "x"):
    """The one series of a two-column table whose other column is text, so blank fields stay inside the series."""
    got = read_columns(folder, {"label": ["r"] * len(values), heading: values})
    (only,) = got.sheets[0].series
    return only
