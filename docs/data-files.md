# Checks on posted data files

`python -m data_check check FILE [FILE ...]` reads spreadsheets that a paper has posted (`.xlsx`, `.csv`, `.tsv`,
`.dta`) and checks each file on its own. This page covers two of its rules. The command also looks for copied
columns, columns that are a multiple or a shift of another, repeated runs and repeated rows.

A result states a pattern that is in the file. It says nothing about why it is there, and ordinary spreadsheets can
produce these patterns. It is a reason to open the file and read the figure legend and the methods.

## What the command prints

For each file it prints the file's name, one line for each result with the note that goes with it, and then what each
check tested, so that a check that tested nothing is not read as a pass. A file it cannot read gets one plain line,
the other files are still checked, and the exit code is 2. `--all` adds what was set aside or left out, and `--json`
gives the working.

The made-up file `examples/spreadsheet-averages.csv` has three columns that are each the average of two others, and
the averages share those others:

```
python -m data_check check examples/spreadsheet-averages.csv
```

```
examples/spreadsheet-averages.csv
  sheet "spreadsheet-averages.csv": D2:D9 equals the average of A2:A9 and B2:B9, in 8 of 8 rows
  sheet "spreadsheet-averages.csv": E2:E9 equals the average of B2:B9 and C2:C9, in 8 of 8 rows
  sheet "spreadsheet-averages.csv": F2:F9 equals the average of A2:A9 and C2:C9, in 8 of 8 rows
  note: Averages that share their sources are reported. An unlabelled average column with its own sources is not. Read the legend and the methods.
  tested, copied columns: 0 columns
  tested, multiples and shifts: 0 columns
  tested, repeated runs: 0 columns
  tested, repeated rows: 8 rows
  tested, averaged columns: 6 columns, and 8 rows with rows and columns exchanged
  tested, evenly spaced groups: 16 groups of three, 0 evenly spaced (0.0%), middle value first 0, second 0, third 0; thresholds: at least 20 groups, at least 40.0% evenly spaced, the middle value in one place in under 90.0%, and a place in the layout judged on its own from 5 evenly spaced
```

Where a line names cells (such as `E2:E9`), give the column headings beside the ranges when you pass it on, reading
them from the file. With rows and columns exchanged a range is a row (such as `B7:G7`): give its row label.

## The older checks

- Copied columns: two columns hold the same value in every row compared, with enough varied values that chance is an
  unlikely explanation.
- Multiples and shifts: in every row compared, one column is another times a constant, or another plus a constant.
  Ordinary constants such as unit conversions are set aside.
- Repeated runs: 10 or more consecutive values of a column appear again, in the same column or another.
- Repeated rows: two or more rows of a sheet hold the same values in every compared column, and there are enough of
  those values (at least 6 filled cells) for this to be unlikely.

The first three need at least 10 numbers down a column with no text between them. The values must also be varied enough:
columns that are mostly whole numbers or short values, repeat one value often, rise or fall steadily, or hold few
different values are not compared. So "0 columns" tested on a short sheet means not tested, not passed.

## What is read

Only typed values. A cell that holds a formula is not read as a number, because a column worked out by a visible
formula is an open summary. The rules take headings, group names and row labels from the text around a block of
numbers. A `.xlsx` file does not keep trailing zeros (2.50 is stored as 2.5).

## An average of other columns

A column is reported when all of these hold. The same is tried with rows and columns exchanged.

- It equals the average of 2 or 3 other columns of its group, to half a unit of the last decimal of its own cell
  (a cell with 12 or more decimals gets one part in a thousand million).
- It matches in at least 4 rows, and in at least 4 of every 5 rows that count. A row in which the source values are
  all the same does not count.
- It has at least 4 different values in the rows that count.
- The chance that unrelated values would match this often is worked out as at most one in a million. Values that are
  all small whole multiples of one unit are treated as whole numbers for this.
- Its average shares sources with another average: both use the same repeat, or one is built from the other and a
  plain repeat.

**Averages that stand alone, each with its own sources, are counted but not reported.** That is the ordinary place of
a mean of repeats.

Left out, and counted by reason:

| Left out | Why |
|---|---|
| a column, or a source of it, whose heading holds a summary word (mean, average, SEM, total, ratio and the like) or a percentage | it says what it is |
| a block of fewer than 4 rows | too few to tell from chance |
| a group headed by numbers | usually a time course or a dose series |
| a column or row of running numbers (145, 146, 147 ...) | it is a label, such as a well or sample number, not a measurement |
| a group of more than 24 columns, or a sheet that would take too much work | matches come by chance, and the run must end |
| a group whose values mostly rise or fall from column to column | a series, not repeats |
| a group too small to hold two columns besides the average and its sources | too little to compare with |
| a column that only copies the average | it is the same value, not a source |

## Groups of three in a perfect line

A group of three is three side-by-side cells, taken in order from a row of 3, 6, 9, 12, 15 or 18 numbers, or three
numbers one above the other with no number just above or below. It is evenly spaced when one value is the average of
the other two, to within one and a half units of the last decimal of the coarsest of the three.

A file is reported when at least 20 groups were tested, at least 40% of them are evenly spaced, and the middle value
does not stand in the same position in 90% or more of the evenly spaced ones. Within a block of numbers, groups in the
same three columns (or rows) that have at least 5 evenly spaced members, 90% or more of them with the middle value in
one position, are treated as a fixed layout, such as a mean beside an upper and a lower value, and are left out of the
decision.

Not tested:

| Left out | Why |
|---|---|
| three whole numbers, or no value with 2 or more decimals | chance alone lines these up too often |
| three equal values | there is no spread to place |
| values so close together that the step is under 20 units of the last decimal | rounding lines them up |
| a run typed low, middle, high (or the reverse) in equal steps, or a header row | usually an axis of times or doses |
| a group whose headings or row label hold a summary word | it says what it is |

A file in which every group is typed with the middle value in the same place is not reported.

## A column of running numbers

A column such as week 1, 2, 3 ... counts as numbers like any other. Beside six repeats it makes each row 7 numbers
wide instead of 6, so the perfect-line rule tests no side-by-side groups, and with rows and columns exchanged the
averaged-columns rule leaves those rows out as headed by numbers. Report those checks as not tested. Do not edit the
person's file. A copy with that column removed may be checked only if the person agrees; then say that the result is
from a changed copy.

## Ordinary readings

Check these before drawing anything from a result.

For averaged columns:

- running or overlapping averages shown as columns
- gaps filled in by interpolation, or single rows or columns filled in from their neighbours
- an overall average built from a group average and a single repeat
- an average of the first two repeats beside the average of all three
- midvalues of pairs (crossing tables), and midpoints between layer edges
- a control column typed twice, with an average after each pair
- unlabelled summary columns
- unit conversions
- the same data shown for two figures

For groups of three in a perfect line:

- values rebuilt from a mean and a spread, for example a mean with that value plus and minus an error
- two repeats beside their average in a layout the fixed-position test did not catch, such as many very small tables
  that change layout
