# Impossible numbers

Free, open-source programs that read the numbers printed in a research paper and report the ones that cannot all be
true at once.

Examples of what they catch:

- a coefficient marked `***` whose own standard error makes that impossible;
- a t value of 0.50 printed beside p = .003;
- an odds ratio whose 95% interval includes 1 printed with p = .002;
- a yes/no variable with mean 0.52 and standard deviation 0.91;
- a mean that no whole number of people could produce;
- a percentage that does not match its own count.

**What a flag is.** A flag says: "as printed, these numbers cannot all be correct." It is arithmetic about what is on
the page. It says nothing about why the numbers disagree, and it is not a finding until a person has checked it
against the printed page. Many flags turn out to be explained by how a table was laid out or read.

## Quickest way: hand it to your AI

Checking a paper is free. You need no API key, and there is nothing to sign up for or pay for here.

You need an AI assistant that can run programs on your computer, such as Claude Code, Codex or Cursor. A plain chat
window that cannot run programs will not do: it can read these files but cannot run them, so it would be guessing.
The computer needs Python 3.13 or later; your assistant can tell you whether it is there.

Open your assistant in a new, empty folder and paste this, with your paper on the last line:

```
Download https://github.com/faulty-data/impossible-numbers into this folder
(git clone, or the ZIP from the green Code button).
Read AGENTS.md in it and follow it exactly.
Then check this paper for numbers that cannot all be true as printed:
PASTE A LINK TO THE PAPER, ITS PUBMED CENTRAL ID (LIKE PMC1234567), OR THE PATH TO ITS PDF
```

What happens next:

1. The assistant asks before it installs anything, then sets the programs up (a minute or two).
2. It gets the paper. Open-access papers in PubMed Central are quickest: it downloads the paper's data file and the
   check takes seconds. For any other paper it types the tables out from your PDF, twice, and checks those.
3. It reports each flag, the arithmetic behind it, and what it could not check.
4. **You** then look at each flagged number on the page of the paper. See [Your responsibility](#your-responsibility).

## Or do it yourself

### Install (five minutes)

Needs Python 3.13 or later (tested on Windows, macOS and Linux with Python 3.13, 3.14 and 3.15). Download this
repository, open a terminal in its folder, then:

Windows (PowerShell or Command Prompt):

```
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[all]"
.venv\Scripts\python -m table_check check examples\regression-with-error.json
```

If Windows says `python` is not found, type `py` in its place on the first line.

Mac or Linux:

```
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[all]"
python -m table_check check examples/regression-with-error.json
```

The last line should print one `FLAG`. If it does, everything is installed.

The other commands on this page are written as `python -m ...`. On Mac or Linux they work as written once the
`source` line has been run in that terminal. On Windows, either type `.venv\Scripts\python` where the page says
`python`, or switch the environment on once per window: `.venv\Scripts\activate.bat` in Command Prompt, or
`.venv\Scripts\Activate.ps1` in PowerShell. If PowerShell answers that running scripts is disabled, run
`Set-ExecutionPolicy -Scope Process RemoteSigned` first; it lasts only until that window is closed.

`pip install -e ".[all]"` installs the programs and every optional part. The `-e` matters: the programs look for
the `protocol/` and `examples/` folders here. For the smallest install, `pip install -e .` is enough for the checks
of typed tables and XML files.

Run the tests (about 5,500; ten to twenty minutes) with `python -m pytest -q`. They need the `[all]` install.

### Check a paper that is in PubMed Central (free, seconds)

Open-access papers in PubMed Central come with a data file (XML) that the programs read directly. Find the paper at
pmc.ncbi.nlm.nih.gov; its id looks like PMC1234567. Download its XML by putting that id, twice, into this address
(the `.1` is the version; if a paper has been revised, `.2` or `.3` may also exist, and the highest is the newest):

```
https://pmc-oa-opendata.s3.amazonaws.com/PMC1234567.1/PMC1234567.1.xml
```

Save it as `paper.xml`. On Mac or Linux, `harvest_tools/influence/s3get.sh 1234567` does the same and saves into
`work/xml/`. Then run both screens. Try them first on the made-up paper that comes with the programs:

```
python -m jats_screens examples/paper-with-errors.xml
python -m text_check scan examples/paper-with-errors.xml
```

The first reads the tables: t or z against p, a 95% interval against p, a ratio outside its own interval, means and
counts against p, impossible means and percentages, and rows copied between tables. It prints one line per flag.
Each line starts with a short code:

| Code | What does not fit |
|---|---|
| `TP` | A t or z value and the p printed beside it |
| `CI` | A 95% interval and its p, or an estimate outside its own interval |
| `T`, `D` | Group means (with a printed t, or by their difference) and the printed p |
| `X` | Group counts and the printed p |
| `C` | A count and its percentage: no whole group size, up to all the table's groups added together, gives that percentage for that count. `cell 13 (54.5)` means the cell printed "13 (54.5)"; `n` is the group size in the nearest heading |
| `G` | A mean that no whole number of people could give |
| `S` | A standard deviation impossible for that mean |
| `DUP` | Rows of numbers repeated between two tables |

`(over)` means the printed p claims more than the numbers give; `(under)` means less. Add `--json` to see the working
behind each flag (for a `C` flag, `at_n` is the percentage the count would be of `n`, and `dmax` is the largest
group size tried: all the table's groups added together). The screen picks columns and group sizes by pattern, so check on the page that it picked the
right ones. The last line counts the rows tested; it does not list them, so an unflagged number is not proof that
it was tested.

The second reads the abstract and running text: every result written like `t(28) = 2.10, p = .045` is recomputed
from its own numbers. It prints one line of JSON per result. Look at `"status"`: `consistent` means the numbers
fit; `inconsistent` and `gross` mean they do not (`gross`: the recomputed p is on the other side of .05); `skip`
means the result was not tested, and `"reason"` says why (for example `no_df`: no degrees of freedom printed;
`adjusted`: the p is an adjusted one).

### Check any other paper: type a table (free, minutes)

Type the table into a small JSON file, exactly as printed, and run:

```
python -m table_check check examples/regression-with-error.json
python -m table_check check examples/odds-ratio-with-error.json
python -m table_check check my-table.json my-table-typed-again.json
```

Give two independent typings when you can: only cells on which both agree are tested, which stops a typing slip from
becoming a flag. The file format, with worked examples, is in [docs/table-format.md](docs/table-format.md).

| Check | What must agree |
|---|---|
| Stars | Significance stars with the coefficient and what is printed beside it: standard error, t or z, p, interval |
| Test statistics | A printed t, p or confidence interval with the coefficient and standard error |
| Yes/no variables | The standard deviation with the mean, for a variable coded 0 or 1 |
| Whole-number means | A mean of whole-number answers with the sample size (GRIM), and its standard deviation (GRIMMER) |
| Counts | Counts with percentages, and parts with totals |
| Possible values | A standard deviation against the printed range; a percentage against whole people |

Reading the output:

- `relations tested: N` counts the comparisons made. `skipped (label): N` counts comparisons not made, with a short
  label for why (for example `missing_cell`; `no_convention`: the notes do not say what a number is;
  `dist_unknown_under`: without the degrees of freedom, whether a result deserved more stars cannot be tested). A
  skip is never a flag. If everything was skipped, nothing was checked: look again at how the table was typed.
- `FLAG` lines give the cells, then the arithmetic, then the full working.
- `held` means the table has so many failures that a misreading of the table is the likelier explanation.
- `rests on the loosened reading: ...` names an assumption the check made that the notes did not state.
- `problem:` lines say the file or the two typings could not be used.

Rules the code follows: every doubt goes the paper's way; only what the table's own notes explain is tested, and
every skip is counted.

## Checking hundreds of papers

There is a full pipeline for checking hundreds of papers without typing anything. It is the only part that needs an
API key and costs money, and nothing above depends on it. It has its own page:
[docs/pipeline.md](docs/pipeline.md).

`python -m table_check -h` lists every command, and each has its own `-h`.

## Every avenue is tried before a flag counts

The quick checks above are the first step, not the last. A flag from them is a reason to look, and the steps below
are how it is tested before it counts. Not every step can be run on every flag: the two-source check, the second
recomputation and the innocent readings need the paper's XML and a rule for that kind of flag (the rules are listed
in [docs/lead-format.md](docs/lead-format.md)), and the blind re-read costs money. Say which steps were not run.

The tools are built to look for reasons a flag is *wrong*: two independent readings, the most lenient reading the
notes allow, a blind re-read, a second recomputation, 55 named innocent readings (one-sided tests, other tests,
rounding, swapped columns, standard errors printed as SDs, and so on), a corrections lookup, and a person's check
against the PDF. A reading that cannot be ruled out counts in the paper's favour. The full list, with what each
reading does to a flag and why, is in [docs/rechecks.md](docs/rechecks.md). To run those steps on one flag, see
[docs/lead-format.md](docs/lead-format.md).

## What leaves your computer

The checks of typed tables and of XML files you already have run entirely on your computer. These parts use the
network:

| Part | Contacts | Sends |
|---|---|---|
| `transcribe`, `route-tables`, `verify`, `balance_check`, `claim_check link-*` | Anthropic API | Pictures or text of the paper's pages, with your key |
| `corpus-*`, `cited_order`, `harvest_tools` list scripts | OpenAlex | Search queries; your OpenAlex key if you set `OPENALEX_API_KEY` |
| `corpus-download` | Publisher sites | Requests for open-licence PDFs |
| `verify`, `lead_tools.steps --notices`, `harvest_tools` correction checks | Crossref, OpenAlex, Europe PMC | The paper's DOI |
| `medical_pool`, `harvest_tools` fetch scripts | Europe PMC, the PubMed Central open-data store | Search queries, paper ids |
| `tools/pool7` | Harvard Dataverse | Requests for open datasets |

Nothing here sends email, posts, or submits anything anywhere. Keys are read from the environment and are not
printed or written to any record.

## What is in the box

| Path | Holds |
|---|---|
| `src/table_check/` | The table checks (`checks/`), the agreement gate, and the pipeline around them: paper lists and downloads (`corpus/`), reading tables from pages (`reading/`), model calls with a budget and ledger (`llm/`), made-up tables with known answers (`synth/`), scoring on known answers (`calib/`), the confirming steps (`verify/`) |
| `src/text_check/` | Test results printed in the text, recomputed from their own numbers |
| `src/jats_screens/` | The table screens for one XML file |
| `src/data_check/` | Checks of shared data files (xlsx, csv, Stata): copied columns, repeated runs, columns that are exact multiples of each other. `python -m data_check calibrate` measures it on made-up files |
| `src/balance_check/` | A screen of the baseline table of a randomized study: are the groups more alike, or less alike, than chance allows? Runs over a pipeline run's stored readings |
| `src/claim_check/` | An abstract sentence that claims an effect its own printed result does not show |
| `src/leads/` | A looser, wider pass over tables already read, to choose what to look at first. Its output is a reading list, never a result. It can take your own list of papers to put first |
| `src/cited_order/`, `src/medical_pool/`, `pool_reports/` | Drawing batches most-cited first; a pool of randomized trials from Europe PMC; reports by pool and topic |
| `lead_tools/` | Working one flag through: a file format for one flag, code steps that recompute it and try innocent readings, a corrections lookup, a ranked queue, and picture pages for checking numbers against the PDF |
| `harvest_tools/` | Working scripts for free scans of large lists of PubMed Central papers. Rougher than the rest, mostly shell scripts for Mac or Linux: read a folder's README first, where it has one |
| `tools/pool7/` | Runs the data-file checks over a list of open datasets (Mac or Linux) |
| `protocol/` | Example settings: thresholds, models, pools, word lists |
| `examples/` | Made-up tables, a made-up paper and a made-up flag file, each with planted errors |
| `tests/` | The tests. Every paper, journal and number in them is made up |

## Your responsibility

This software is provided as is, with no warranty. It can be wrong: it can flag numbers that are fine and miss
numbers that are not. You are responsible for how you use it and for anything you say, write or publish on the
strength of its output. The people who made it are not responsible for the results you produce with it or for
what you do with them.

Treat every flag as a lead, not a result. Before you rely on one or say anything about a paper: look at every
questioned number on the page of the paper with your own eyes, double-check each finding, and redo the arithmetic
yourself, more than once.

## Limits, stated plainly

- A flag is arithmetic on what is printed. It cannot tell one cause from another, and it says nothing about anyone's
  intent.
- The screens in `jats_screens` and `harvest_tools` read table layouts by pattern and do misread some. Expect noise:
  a p that belongs to another column, a column headed t that holds coefficients, a shifted row.
- The model reading step makes mistakes too, which is why each table is read twice and disagreements are dropped.
- Most of `harvest_tools`, and all of `tools/pool7` and `pool_reports`, have no tests in this repository.
- Comments in the code that mention "amendment 1.4", "protocol 2.1" and the like refer to the version history of
  the rules as they were developed. The example protocol here starts again at version 0.1. In made-up test data,
  "honest" means only "built with no planted error".
- Before you say anything about a paper: check the flag against the PDF yourself, look for a published correction,
  and try every reading under which the numbers would fit.
- Shared datasets you download for the data checks may hold records about people. Keep them on your computer.
- Flag files and picture pages name a paper. Keep them outside this folder; the tools refuse to write them here.

## Credits

The whole-number checks follow GRIM (Brown and Heathers, 2017) and GRIMMER (Anaya, 2016). Recomputing test results
printed in running text follows the idea of statcheck (Nuijten and colleagues, 2016). The code here is independent.

## Problems

Open an issue on this repository. Ideas for improvements are welcome. Do not put a key, a password or a private
file in an issue.

**Please do not post claims about specific papers, authors or journals here.** Issues are for the software only.

## Licence

MIT. See [LICENSE](LICENSE).
