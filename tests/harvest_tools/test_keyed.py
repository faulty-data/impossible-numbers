import email.message
import io
import json
import types
import urllib.request

import pytest

from harvest_tools.keyed import ENV, KeyedOpener, main

KEY = "k3y-NOT-real-123"


class Resp:
    def __init__(self, headers=None):
        self.headers = headers or {}


class Inner:
    def __init__(self, headers=None):
        self.seen = []
        self.headers = headers

    def open(self, request, timeout=None):
        self.seen.append((request, timeout))
        return Resp(self.headers)


def _auth(request):
    return request.unredirected_hdrs.get("Authorization") or request.headers.get("Authorization")


def test_key_goes_to_openalex_over_https_only():
    inner = Inner()
    op = KeyedOpener(inner, KEY)
    for url, expect in [("https://api.openalex.org/works?filter=x", f"Bearer {KEY}"),
                        ("http://api.openalex.org/works", None),
                        ("https://api.openalex.org.evil.example/works", None),
                        ("https://example.org/a.pdf", None),
                        ("https://api.openalex.org:8443/works", None)]:
        r = urllib.request.Request(url)
        op.open(r, timeout=5)
        assert _auth(r) == expect, url
        assert KEY not in r.full_url
    assert [t for _, t in inner.seen] == [5] * 5


def test_key_is_not_sent_on_to_a_redirect_target():
    r = urllib.request.Request("https://api.openalex.org/works")
    KeyedOpener(Inner(), KEY).open(r)
    assert "Authorization" not in r.headers          # unredirected only


def test_allowance_is_kept_from_openalex_replies_only():
    op = KeyedOpener(Inner({"X-RateLimit-Remaining": "0.91", "X-RateLimit-Limit": "1"}), KEY)
    op.open(urllib.request.Request("https://example.org/"))
    assert op.remaining is None
    op.open(urllib.request.Request("https://api.openalex.org/works"))
    assert (op.remaining, op.limit) == ("0.91", "1")


@pytest.mark.parametrize("bad", ["", " abc", "a b", "abc\n"])
def test_bad_key_is_refused(bad):
    with pytest.raises(ValueError):
        KeyedOpener(Inner(), bad)


def test_no_key_asks_nothing(capsys):
    called = []
    code = main(["pool3", "out", "--earlier-pool", "a", "--protocol", "p.toml"], environ={},
                harvests={"pool3": lambda *a: called.append(a)}, make=lambda k: called.append(k))
    assert code == 2 and called == []
    assert ENV in capsys.readouterr().err


def test_summary_printed_and_key_never_printed(capsys):
    got = {}

    def harvest(protocol, out, earlier, fetcher):
        got.update(protocol=protocol, out=out, earlier=earlier, fetcher=fetcher)
        return types.SimpleNamespace(queries=3, requests=7, candidates=5, unparsed=0, left_out_earlier_pools=1,
                                     duplicates=2, dropped_no_exact_phrase=4, dropped_abstract_unreadable=0)

    opener = types.SimpleNamespace(remaining="0.5", limit="1")
    code = main(["pool3", "out", "--earlier-pool", "a", "--earlier-pool", "b", "--protocol", "p.toml"],
                environ={ENV: KEY}, harvests={"pool3": harvest}, make=lambda k: ("FETCHER", opener))
    text = capsys.readouterr()
    assert code == 0 and got["fetcher"] == "FETCHER" and [str(p) for p in got["earlier"]] == ["a", "b"]
    assert "candidates: 5" in text.out and "dropped no exact phrase: 4" in text.out
    assert "allowance left today: 0.5 of 1" in text.out
    assert KEY not in text.out + text.err


def test_failure_message_hides_the_key(capsys):
    def harvest(*a):
        raise RuntimeError(f"page 1: HTTP 429 for ...api_key={KEY}")

    code = main(["pool4", "out", "--earlier-pool", "a", "--protocol", "p.toml"], environ={ENV: KEY},
                harvests={"pool4": harvest}, make=lambda k: ("F", types.SimpleNamespace(remaining="0", limit="1")))
    err = capsys.readouterr().err
    assert code == 2 and "HTTP 429" in err and KEY not in err and "allowance left today: 0 of 1" in err


def test_real_fetcher_sends_the_header_and_records_plain_urls(tmp_path):
    """The checker's own fetcher, with the keyed opener underneath: the URL it is asked for is unchanged."""
    from table_check.corpus.fetch import HttpFetcher

    sent = []

    class FakeResp:
        status = 200

        def __init__(self, body, url):
            self._b = io.BytesIO(body)
            self._url = url
            self.headers = email.message.Message()
            for k, v in (("Content-Type", "application/json"), ("X-RateLimit-Remaining", "0.9"), ("X-RateLimit-Limit", "1")):
                self.headers[k] = v

        def read(self, n=-1):
            return self._b.read(n)

        def geturl(self):
            return self._url

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class FakeInner:
        def open(self, request, timeout=None):
            sent.append((request.full_url, _auth(request)))
            if request.full_url.endswith("/robots.txt"):
                return FakeResp(b"", request.full_url)
            return FakeResp(json.dumps({"meta": {"count": 0}, "results": []}).encode(), request.full_url)

    op = KeyedOpener(FakeInner(), KEY)
    f = HttpFetcher(interval_s=0.0, opener=op, sleep=lambda s: None)
    url = "https://api.openalex.org/works?filter=x&per_page=200&page=1"
    res = f.get(url, max_bytes=10_000)
    assert res.status == 200
    works = [(u, a) for u, a in sent if "/works" in u]
    assert works == [(url, f"Bearer {KEY}")]
    assert op.remaining == "0.9"
