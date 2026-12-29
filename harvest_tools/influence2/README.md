# In-text p-value scan of large paper lists

Working scripts for a free pass (no model calls for the scan itself) over open-licence papers with a PubMed
Central copy, listed by OpenAlex citation count. A hit is a reason to read the page, never a finding.

Set `WORK` to a scratch folder (default `./work`).

- `list_pages.py OUT N FILTER` lists papers. OpenAlex cursor paging needs a key, so it pages to 10,000 and then
  continues below the last citation count. `newlist.py` drops papers already read; `r2dl.sh` downloads as lists grow.
- `s3get.sh ID` fetches one XML from the PubMed Central open-data copy.
- `drive.sh LIST OUTDIR` runs the in-text check (`src/text_check`) in 4 shards and steps past any file that stalls
  for 40 s. Run it again after more files arrive: it resumes.
- `triage.py OUTDIR...` keeps results far from the line (printed significant with computed p at least .10, or printed
  not significant with computed p below .01), one record per paper, most cited first.
- `packets.py` writes reading packets (abstract, the hit's paragraph, first discussion paragraph); `brief.md` is the
  brief for a screening read by a language model. The screen only sorts: a person or code checks every LEAD and MAYBE
  against the text, and nothing is a finding before the confirming steps and a person's check against the page.
- `ctx.py PMCID words...` prints paragraphs; `tab.py PMCID` prints tables; `corr.sh DOI` looks for notices that update
  a DOI (Crossref) and the retraction flag (OpenAlex).
- `ci_check.py`, `ci_run.py`: in an abstract, a ratio printed with a 95% CI and a p where the two disagree about the
  null by a wide margin (CI clear of 1 with p >= .10, or CI spanning 0.95-1.05 with p <= .01). On made-up known
  answers (seed 7): 0 of 30,000 consistent results flagged, 975 of 975 planted mismatches caught.
- `prop_check.py`, `prop_run.py`: in an abstract, two groups given as events/total with a p where the counts and the
  p fall on opposite sides of .05. On made-up known answers: 0 of 20,000 consistent results flagged.
- `blind-reread-brief.md`: the brief for a separate reader that copies sentences and tables without being told what
  is expected.

When reading a flagged row, read the whole table, never a cut of it.
