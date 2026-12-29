"""Run the pool 3 or pool 4 harvest with an OpenAlex API key.

OpenAlex gives requests without a key a small daily allowance shared by a whole network; a free account's key raises
it. The key is read from the environment variable OPENALEX_API_KEY and sent as an Authorization header, only to
https://api.openalex.org. It is never printed, never put in a URL and never written to a file: the harvest record
keeps the same URLs it would keep without a key. The harvest itself is the checker's own, unchanged.

    python -m harvest_tools.keyed pool3 OUT --earlier-pool POOL1 --earlier-pool POOL2 --protocol protocol/protocol.toml
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ENV = "OPENALEX_API_KEY"
HOST = "api.openalex.org"


class KeyedOpener:
    """Wraps an opener: adds the key to requests for https://api.openalex.org and to no other request, and keeps
    the allowance OpenAlex last reported."""

    def __init__(self, inner, key: str):
        if not key or key != key.strip() or any(c.isspace() for c in key):
            raise ValueError(f"{ENV} is empty or holds white space")
        self._inner = inner
        self._key = key
        self.remaining: str | None = None
        self.limit: str | None = None

    def open(self, request, timeout=None):
        parts = urllib.parse.urlsplit(request.full_url)
        if parts.scheme == "https" and parts.hostname == HOST and parts.port in (None, 443):
            request.add_unredirected_header("Authorization", f"Bearer {self._key}")
        resp = self._inner.open(request, timeout=timeout)
        headers = getattr(resp, "headers", None)
        if headers is not None and parts.hostname == HOST:
            self.remaining = headers.get("X-RateLimit-Remaining", self.remaining)
            self.limit = headers.get("X-RateLimit-Limit", self.limit)
        return resp


def keyed_fetcher(key: str):
    from table_check.corpus.fetch import HttpFetcher, NoRedirect

    opener = KeyedOpener(urllib.request.build_opener(NoRedirect()), key)
    return HttpFetcher(interval_s=2.0, timeout_s=60.0, deadline_s=300.0, opener=opener), opener


def main(argv=None, environ=None, harvests=None, make=keyed_fetcher) -> int:
    ap = argparse.ArgumentParser(prog="python -m harvest_tools.keyed", description=__doc__.split("\n\n")[0])
    ap.add_argument("pool", choices=("pool3", "pool4"))
    ap.add_argument("out_dir")
    ap.add_argument("--earlier-pool", action="append", required=True, dest="earlier_pools",
                    help="an earlier pool's harvest folder, in the protocol's order; give once per pool")
    ap.add_argument("--protocol", required=True)
    args = ap.parse_args(argv)
    key = (os.environ if environ is None else environ).get(ENV)
    if not key:
        print(f"the environment variable {ENV} is not set; nothing was asked of OpenAlex", file=sys.stderr)
        return 2
    if harvests is None:
        from table_check.corpus.pools34 import harvest_pool3, harvest_pool4
        harvests = {"pool3": harvest_pool3, "pool4": harvest_pool4}
    try:
        fetcher, opener = make(key)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    try:
        s = harvests[args.pool](Path(args.protocol), Path(args.out_dir), [Path(d) for d in args.earlier_pools], fetcher)
    except Exception as exc:                       # the checker's own message, with the allowance beside it
        print(f"{type(exc).__name__}: {exc}".replace(key, "[key]"), file=sys.stderr)
        _allowance(opener, sys.stderr)
        return 2
    for name in ("queries", "requests", "candidates", "unparsed", "left_out_earlier_pools", "duplicates",
                 "dropped_no_exact_phrase", "dropped_abstract_unreadable"):
        if hasattr(s, name):
            print(f"{name.replace('_', ' ')}: {getattr(s, name)}")
    _allowance(opener, sys.stdout)
    return 0


def _allowance(opener, stream) -> None:
    if getattr(opener, "remaining", None) is not None:
        print(f"OpenAlex allowance left today: {opener.remaining} of {opener.limit}", file=stream)


if __name__ == "__main__":
    sys.exit(main())
