# Impossible-values screens on JATS tables

Working scripts for a free screen (no model calls) of the tables in JATS XML, the format PubMed Central serves.
A flag is a reason to read the page, never a finding. Run with `PYTHONPATH=src` so the checker's own arithmetic
(`table_check.parse`, `table_check.checks.grim`) is used. Set `WORK` to a scratch folder (default `./work`).

For one paper or a handful, use the packaged form instead: `python -m jats_screens paper.xml` (see the main README).

- `list.py OUT FILTER [PAGES]`, `list_years.sh NAME FILTER [PAGES] [FIRST_YEAR] [LAST_YEAR]`: paper lists from OpenAlex. `get.sh PMCID`, `fetch_all.sh LISTS...`: XML.
- `pv_jats.py OUT FILES|@LIST`: C (k (%) against the column's n), G (GRIM), S (GRIMMER) under columns that print n.
  Rounding, truncation and double rounding are all allowed; `rank.py` keeps tables where most means pass.
- `diff_jats.py`: D (means, SDs and n against the printed p; grade A survives reading the SDs as SEs), X (counts
  against the printed p).
- `tp_jats.py`: printed t or z against the printed p in the same row; needs only a t and a p column.
- `ci_jats.py`: a printed 95% interval against the printed p in the same row (ratios against 1, B with Lower/Upper
  columns against 0), and ratios printed outside their own interval. `showci.py` lists the papers.
- `dup_jats.py`: identical numeric rows in two tables of one paper.
- `cnt_p.py`, `hr_*.py`, `wald*.py`: counts against p, hazard-ratio rows, Wald rows.
- `dump.py XML [TABLE...]`: print a paper's abstract and tables for reading.
- `incr.sh`, `roll.sh`, `cycle.sh`, `med.sh`: screen newly fetched XML only; `showtp.py`: list flagged papers not yet
  read; `chk.sh DOI`: corrections check (Crossref update-to and updates filter, OpenAlex, Europe PMC, and a local copy
  of the Retraction Watch file named by `RETRACTION_WATCH_CSV`).

What to expect: papers with several t-against-p or interval-against-p flags are the ones to read first.
Known noise: columns headed T that hold coefficients, betas copied into the t column, shifted columns,
a p that belongs to a whole variable or to another column.
Other arithmetic that is useful by hand: the largest possible SD on a bounded scale, the largest possible Wilcoxon Z
(with ties it is the square root of n), F against R2, totals against the range of their parts.
