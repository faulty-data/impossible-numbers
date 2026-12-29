# Checking hundreds of papers: the whole pipeline

You do not need any of this to check one paper. Checking one paper is free and needs no key: see the
[README](../README.md).

This page is for checking hundreds of papers without typing anything. It is the only part of this repository that
needs an API key and costs money: a language model reads the tables from the pages, and you pay for those calls.

It needs the `[all]` install, a Chrome or Chromium browser for one step (making practice pages), and your own
Anthropic API key. In order:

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
   `python -m cited_order` draws batches most-cited first (see [cited-order.md](cited-order.md)).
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
