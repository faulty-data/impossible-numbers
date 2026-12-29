# Most-cited pass: table and text screens on PubMed Central XML

Working scripts for a free pass (no model calls) over open-licence papers that have a PubMed Central copy,
listed by citation count from OpenAlex. A hit is a reason to read the page, never a finding.

Set `WORK` to a scratch folder (default `./work`). Full text comes from the PubMed Central open-data copy
(pmc-oa-opendata.s3.amazonaws.com).

- `list_most_cited.py OUT N SUBFIELDS`, `list_by_year.py OUT FIRST_YEAR LAST_YEAR SUBFIELDS` list papers; `doi2pmc_oa.py` maps DOIs to
  PubMed Central ids; `s3get.sh PMCID` fetches one XML; `fetch_new.sh` fetches what a list still lacks.
- `jtab.py OUT FILES...` reads tables from the XML: stars against coefficient (SE) read the paper's way (rounding,
  one tail), B/SE against the printed p, repeated rows, and a mean or median outside the printed min-max.
- `text_scan.py DIR OUT` runs the in-text p-value check (`src/text_check`) on every file and keeps the results that
  are far from the printed value. `scan_new.py`, `triage.py` and `show.py` screen and list new hits.

Known noise: standardised estimates printed beside unstandardised SEs, shifted columns, covariate rows, and a model F
printed beside a coefficient's p.
