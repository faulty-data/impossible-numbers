# Impossible numbers

Programs that read the numbers printed in a research paper and report the ones that cannot all be true at once.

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

## Start here (five minutes)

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

Using an AI assistant? Point it at [AGENTS.md](AGENTS.md).

## Three ways to check one paper, quickest first

### 1. Screen a paper's XML (free, seconds)

Open-access papers in PubMed Central can be downloaded as XML. Find the paper at pmc.ncbi.nlm.nih.gov; its id looks
like PMC1234567. On Mac or Linux, `harvest_tools/influence/s3get.sh 1234567` fetches one into `work/xml/`; otherwise
use PubMed Central's open-access download service. Then:

```
python -m jats_screens examples/paper-with-errors.xml
python -m text_check scan examples/paper-with-errors.xml
```

The first reads the tables: t or z against p, a 95% interval against p, a ratio outside its own interval, means and
counts against p, impossible means and percentages, and rows copied between tables. It prints one line per flag.

The second reads the abstract and running text: every result written like `t(28) = 2.10, p = .045` is recomputed
from its own numbers. It prints one line of JSON per result. Look at `"status"`: `consistent` means the numbers
fit; anything else (`inconsistent`, `gross`) means they do not, and `"reason"` says how. `gross` means the
recomputed p is on the other side of .05.

### 2. Type a table and check it (free, minutes)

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
  label for why (for example `missing_cell`, or `no_convention`: the notes do not say what a number is). A skip is
  never a flag. If everything was skipped, nothing was checked: look again at how the table was typed.
- `FLAG` lines give the cells, then the arithmetic, then the full working.
- `held` means the table has so many failures that a misreading of the table is the likelier explanation.
- `rests on the loosened reading: ...` names an assumption the check made that the notes did not state.
- `problem:` lines say the file or the two typings could not be used.

Rules the code follows: every doubt goes the paper's way; only what the table's own notes explain is tested, and
every skip is counted.

### 3. The whole pipeline, for many papers (uses a language model; costs money)

This is the route for checking hundreds of papers without typing anything. It needs the `[all]` install, a Chrome or
Chromium browser for one step (making practice pages), and your own Anthropic API key. In order:

1. **Write your protocol.** `protocol/protocol.toml` and the lists beside it are examples. Replace every placeholder
   (each is marked), refresh each `*_sha256` value the file pins (the file's comments say how), set
   `status = "FROZEN"`, and run `python -m table_check freeze-protocol`. Post the frozen file somewhere public and
   run `python -m table_check record-posting URL`. The pipeline refuses to read real papers until this is done, so
   that nobody, you included, can tune the rules after seeing results. Any later change to the protocol or the code
   needs a new freeze.
2. **Measure before you trust.** `python -m table_check synth OUT --n 200 --honest 5` writes made-up tables with
   known answers (add `--no-render` to skip the page pictures, which need Chrome); `python -m table_check calibrate
   OUT/truth --perfect` scores the arithmetic on them. The `calibration-*` and `calibrate-*` commands do the same
   for the model reading on papers with known answers.
3. **Draw and download papers.** `corpus-harvest`, `corpus-harvest-pool2/3/4`, `corpus-sample`, `corpus-download`,
   `corpus-batch`, `corpus-hand-list`, `corpus-import`, `corpus-verify`. Open-licence (Creative Commons) papers
   only; the licence is recorded per paper and read again from the PDF. Downloads obey robots.txt and are paced.
   `python -m cited_order` draws batches most-cited first (see [docs/cited-order.md](docs/cited-order.md)).
4. **Read the tables.** `cut-tables` finds each table on its page; `route-tables` sorts them; `transcribe --tables`
   has a model type each table twice, independently. These need the environment variable `ANTHROPIC_API_KEY` and
   `--budget DOLLARS`. Run with `--dry-run` first: it prints the calls and their worst-case cost and calls nothing.
   Every call is priced in a ledger, the run pauses at 80% of the budget and stops at 100%.
5. **Check.** `python -m table_check run PAIRS RESULTS --real-papers` runs the arithmetic on the agreed tables.
6. **Confirm each flag.** `python -m table_check verify` re-reads the flagged cells blind from the page, looks for a
   published correction and reads the paper for an innocent explanation; `key-results` sorts flags by whether the
   abstract or conclusions rest on them. `python -m lead_tools.phone_page` then builds a page of picture crops,
   with the numbers boxed, for a person to compare with the PDF.

The folders these commands pass along: a **corpus** folder (the paper list, licences and PDFs), a **tables** folder
(page crops of each table), a **pairs** folder (two typed files per table), and a **results** folder (a summary, one
outcome per table, one page per flag, and the spending ledger).

`python -m table_check -h` lists every command, and each has its own `-h`.

## Every avenue is tried before a flag counts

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
