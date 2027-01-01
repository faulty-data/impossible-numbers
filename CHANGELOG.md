# Changes

Newest first.

## 0.2.0

Released: January 2027

- New `wording_check` (`python -m wording_check paper.xml`): finds sentences where a change of "c%" between two
  percentages can be read as a percentage change or as a gap in percentage points. Its `unclear_wording` result is
  about wording, not an impossible number. For most papers it prints nothing.
- New `python -m data_check check FILE [FILE ...]` checks posted spreadsheets, with two new rules: repeats that equal
  the average of other repeats, when the averages share sources; and groups of three in a perfect line. Workbooks
  that hold chart sheets can now be read.
- `jats_screens`: the line for a `C` flag now shows the range of group sizes tried. The `--json` output is unchanged.
- `text_check`: in an abstract, headings, sections and list items now end a sentence, so that a word in a heading or
  in another item no longer counts as part of a test's sentence. This and the new version number change
  `text_check`'s fingerprint:
  - 0.1.0: `a4bf3cb140db1eb1f5bdcc2a754eec7193b444999f275d9b68357dc1f1f1857c`
  - 0.2.0: `136d1462960d9dda9e7ec25c9a85bba163fb2ac2d2633ec77b0ee1149609f1ce`
- New `python -m lead_tools notices DOI`: asks Crossref for a correction, retraction or expression of concern.
- Documents: new [docs/data-files.md](docs/data-files.md), and notes in [docs/lead-format.md](docs/lead-format.md) on
  starred results and on a count against its percentage.

## 0.1.0

First public version.
