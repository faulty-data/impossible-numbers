# Journal check on PDF text

Working scripts for checking the open papers of one journal when it has no PubMed Central copies. No model calls.
A flag is a reason to read the page, never a finding.

- `list.py ISSN OUT [YEARS]` lists the journal's recent works from OpenAlex with licence and open locations.
- `pdfstars.py FILES` reads `pdftotext -layout` output: a starred coefficient with (SE), (t) or (p) on the next line,
  read the paper's way (rounding bounds, one tail, normal critical values; the usual .10/.05/.01 legend unless the
  paper prints another standard one). Known answers: a planted 0.205*** (0.517) is caught; consistent neighbours pass.
- `pdfrows.py FILES`: identical numeric rows under different labels; mean or median outside the printed min-max.
- The in-text check (`src/text_check`) can be run on the same text wrapped as minimal XML.
