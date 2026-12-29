# Drawing batches in cited order

A pool is one list of papers drawn under one rule of the protocol file: pool 1 is the journal list (`[corpus]`),
pools 2 to 4 are the `[pool2]` to `[pool4]` tables, and pool 5 is the randomized-trial pool of `medical_pool`. The
code also knows pools 6 and 8 (lists you keep yourself, named in the protocol); the example protocol has neither.

Within each pool, papers are read in descending OpenAlex cited-by count, and equal counts
keep the pool's registered seeded order.

## The rule

From the day a pool's order record is drawn, that pool's batches are drawn only with `python -m cited_order batch`.

Why: `corpus-batch`, which is pinned in `table_check` by the frozen record, resumes from the highest seeded rank
tried so far. After a batch in cited order that rank can be far down the sample, so `corpus-batch` would skip the
untried papers that come before it in the seeded order. It does not refuse by itself. For pool 5, the default draw of `medical_pool` does refuse
once the record exists.

## Drawing the counts, once for each pool

Install the programs (see the README) and set the environment variable `OPENALEX_API_KEY` to your own OpenAlex key.

    python -m cited_order draw --pool pool2 --seeded CORPUS/sample.json --after BATCH1 BATCH2

- `--seeded` is the `sample.json` in the pool's own folder (for pool 8, the kept list that a `[pool8]` table in your protocol names).
- `--after` names every batch folder already drawn, and for pool 1 the pilot's folder too. Their papers are left out.
- Pool 5 also takes `--part`, such as `--part part1`; each part has its own record.

This writes `cited-order/counts-<pool>[-<part>].jsonl` and `cited-order/order-<pool>[-<part>].json` beside the
seeded file. The record holds the counts file's checksum and the date. While it is there, the counts are not read
again. Do not delete or move it. Do not copy a pool's folder and draw from the copy.

## Drawing a batch

    python -m cited_order batch --pool pool2 --seeded CORPUS/sample.json --after BATCH1 BATCH2 \
        --out NEW_BATCH --size N --max-downloads M

- `--after`: every batch folder drawn so far, in the order drawn. For pools 1 to 4 it starts with the pool's own
  folder (pool 1: the pilot), as for `corpus-batch`.
- `--size`: for pools 1 to 4, the protocol's sample size; for pool 5, 500.
- `--max-downloads`: the most download requests this run may make.
- Pools 1 to 4 also need the frozen protocol recorded as posted.

Exit codes: 0 done; 2 refused; 4 request limit reached; 6 the order ran out before the batch was full.

A batch stopped at the limit is carried on by running the same command again. No later batch is drawn until it is
finished. If a pool 5 run is interrupted, the register `batches-drawn.jsonl` keeps the folder marked `drawing`;
run the same command again to finish it.

Pools 6 and 8 have no batch draw. Pool 7 is not covered by these commands.
