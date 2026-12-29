# tests/corpus/test_fetch.py
import gzip
import http.client
import io
import random
import tracemalloc
import zlib
import urllib.error
import urllib.request
import urllib.response
from datetime import datetime, timedelta, timezone
from email.message import Message
import pytest
from table_check.corpus import utc_stamp, write_bytes_atomic, write_json, write_jsonl
from table_check.corpus.fetch import USER_AGENT, FakeFetcher, FetchError, FetchResult, HttpFetcher, NoRedirect, Pacer
A, B, C = "https://example.org/a.pdf", "https://example.org/b.pdf", "https://example.org/c.pdf"
def test_fake_fetcher_replays_and_records():
    ok = FetchResult(200, "application/pdf", b"%PDF-1.7 abc", "example.org")
    f = FakeFetcher({A: ok, B: FetchError("timeout")})
    assert f.get(A, max_bytes=100) == ok and ok.truncated is False
    with pytest.raises(FetchError) as e:
        f.get(B, max_bytes=100)
    assert e.value.kind == "timeout"
    with pytest.raises(FetchError) as e:
        f.get(C, max_bytes=100)
    assert e.value.kind == "not_scripted"
    assert f.requested == [A, B, C]
def test_fake_fetcher_cuts_at_max_bytes():
    f = FakeFetcher({A: FetchResult(200, None, b"0123456789", None)})
    assert f.get(A, max_bytes=4) == FetchResult(200, None, b"0123", None, truncated=True)
    assert f.get(A, max_bytes=10).truncated is False
def test_pacer_spaces_requests():
    t, slept = [100.0], []
    def sleep(s):
        slept.append(s); t[0] += s
    p = Pacer(2.0, clock=lambda: t[0], sleep=sleep)
    p.wait(); t[0] += 0.5; p.wait(); t[0] += 5.0; p.wait()
    assert slept == [1.5] and p.interval_s == 2.0
def test_user_agent_is_generic():
    from table_check import __version__
    assert USER_AGENT == f"table-check/{__version__} (corpus tool for academic research)"
    assert USER_AGENT == "table-check/0.1.0 (corpus tool for academic research)"     # today's version
def test_no_network_in_corpus_tests():
    import socket
    s = socket.socket()
    try:
        with pytest.raises(RuntimeError):
            s.connect(("127.0.0.1", 9))
    finally:
        s.close()
def test_fetch_error_kinds():
    assert FetchError("robots").kind == "robots" and str(FetchError("robots")) == "robots"
    with pytest.raises(ValueError):
        FetchError("something else")
def test_utc_stamp():
    assert utc_stamp(datetime(2026, 12, 14, 6, 0, 5, 999, tzinfo=timezone.utc)) == "2026-12-14T06:00:05Z"
    assert utc_stamp(datetime(2026, 12, 14, 7, 0, tzinfo=timezone(timedelta(hours=1)))) == "2026-12-14T06:00:00Z"
    with pytest.raises(ValueError):
        utc_stamp(datetime(2026, 12, 14))
def test_atomic_writers(tmp_path):
    write_bytes_atomic(tmp_path / "raw" / "openalex" / "a.bin", b"\x00\r\n")      # parent folders are made
    write_json(tmp_path / "j" / "b.json", {"z": 1, "a": "é"})
    write_jsonl(tmp_path / "c.jsonl", [{"b": 2, "a": 1}, {"a": None}])
    write_jsonl(tmp_path / "d.jsonl", [])
    assert (tmp_path / "raw" / "openalex" / "a.bin").read_bytes() == b"\x00\r\n"
    assert (tmp_path / "j" / "b.json").read_bytes() == '{\n  "a": "é",\n  "z": 1\n}\n'.encode("utf-8")
    assert (tmp_path / "c.jsonl").read_bytes() == b'{"a":1,"b":2}\n{"a":null}\n'
    assert (tmp_path / "d.jsonl").read_bytes() == b""
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["a.bin", "b.json", "c.jsonl", "d.jsonl"]
ROBOTS = "https://example.org/robots.txt"
class Resp:
    def __init__(self, body, ctype="application/pdf", url=A, status=200, on_read=None):
        self._buf, self.status, self._url, self._on_read = io.BytesIO(body), status, url, on_read
        self.headers = Message(); self.headers["Content-Type"] = ctype
    def read(self, n=-1):
        if self._on_read:
            self._on_read()
        return self._buf.read(n)
    def geturl(self): return self._url
    def __enter__(self): return self
    def __exit__(self, *exc): return False
class Opener:
    def __init__(self, routes): self.routes, self.seen = routes, []
    def open(self, req, timeout=None):
        self.seen.append((req.full_url, req.get_header("User-agent"), timeout))
        r = self.routes[req.full_url]
        if isinstance(r, BaseException):
            raise r
        return r
def http_error(url, code): return urllib.error.HTTPError(url, code, "status", Message(), None)
def fetcher(routes, **kw):
    o = Opener(routes)
    return HttpFetcher(opener=o, **{"interval_s": 0.0, "sleep": lambda s: None, **kw}), o
def test_get_sends_the_user_agent_and_reads_the_body():
    f, o = fetcher({ROBOTS: Resp(b"User-agent: *\nDisallow: /private/\n", "text/plain; charset=utf-8", ROBOTS),
                    A: Resp(b"%PDF-1.7 x")})
    assert f.get(A, max_bytes=100) == FetchResult(200, "application/pdf", b"%PDF-1.7 x", "example.org", False)
    assert o.seen == [(ROBOTS, USER_AGENT, 60.0), (A, USER_AGENT, 60.0)]
def test_robots_disallow_is_obeyed_and_read_once():
    private = "https://example.org/private/b.pdf"
    f, o = fetcher({ROBOTS: Resp(b"User-agent: *\nDisallow: /private/\n", "text/plain", ROBOTS), A: Resp(b"%PDF-"),
                    private: Resp(b"%PDF-")})
    for _ in range(2):
        with pytest.raises(FetchError) as e:
            f.get(private, max_bytes=100)
        assert e.value.kind == "robots"
    f.get(A, max_bytes=100)
    assert [u for u, _, _ in o.seen] == [ROBOTS, A]
def test_robots_missing_allows_server_error_or_no_answer_refuses():
    f, o = fetcher({"https://a.example/robots.txt": http_error("https://a.example/robots.txt", 404),
                    "https://a.example/x.pdf": Resp(b"%PDF-", url="https://a.example/x.pdf"),
                    "https://b.example/robots.txt": http_error("https://b.example/robots.txt", 503),
                    "https://c.example/robots.txt": urllib.error.URLError("down")})
    assert f.get("https://a.example/x.pdf", max_bytes=10).status == 200
    for host in ("b.example", "c.example"):
        with pytest.raises(FetchError) as e:
            f.get(f"https://{host}/x.pdf", max_bytes=10)
        assert e.value.kind == "robots"
    assert "https://b.example/x.pdf" not in [u for u, _, _ in o.seen]
def test_http_error_is_a_status_not_an_exception():
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: http_error(A, 403)})
    assert f.get(A, max_bytes=100) == FetchResult(403, None, b"", "example.org", False)
def test_body_cut_at_max_bytes():
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Resp(b"%PDF-0123456789")})
    assert f.get(A, max_bytes=4) == FetchResult(200, "application/pdf", b"%PDF", "example.org", True)
def test_network_failures_have_kinds():
    x, y, z = "https://example.org/x", "https://example.org/y", "https://example.org/z"
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), x: urllib.error.URLError(TimeoutError()),
                    y: TimeoutError(), z: ConnectionResetError()})
    kinds = []
    for u in (x, y, z):
        with pytest.raises(FetchError) as e:
            f.get(u, max_bytes=10)
        kinds.append(e.value.kind)
    assert kinds == ["timeout", "timeout", "connection"]
def test_only_http_and_https():
    f, o = fetcher({})
    for u in ("ftp://example.org/a.pdf", "file:///etc/hosts", "https:///nohost"):
        with pytest.raises(FetchError) as e:
            f.get(u, max_bytes=10)
        assert e.value.kind == "scheme"
    assert o.seen == []
def test_requests_are_paced():
    t, slept = [0.0], []
    def sleep(s):
        slept.append(s); t[0] += s
    c = "https://example.org/c.pdf"
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Resp(b"%PDF-1"), c: Resp(b"%PDF-2", url=c)},
                   interval_s=2.0, clock=lambda: t[0], sleep=sleep)
    f.get(A, max_bytes=10); f.get(c, max_bytes=10)
    assert slept == [2.0, 2.0]                                   # robots, then A after 2 s, then c after 2 s
def test_final_host_after_a_redirect():
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Resp(b"%PDF-1", url="https://cdn.example.net/a.pdf")})
    assert f.get(A, max_bytes=10).final_host == "cdn.example.net"
def test_a_whole_request_has_a_deadline():
    t = [0.0]
    def slow(): t[0] += 200.0                                    # each chunk takes 200 s to arrive
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Resp(b"%PDF-" + bytes(200_000), on_read=slow)},
                   clock=lambda: t[0])
    with pytest.raises(FetchError) as e:
        f.get(A, max_bytes=1_000_000)
    assert e.value.kind == "timeout" and f.deadline_s == 300.0
class Tracked(io.BytesIO):
    """A response body that notes whether it was closed and how much was read."""
    def __init__(self, data=b""):
        super().__init__(data); self.was_closed = False
    def close(self):
        self.was_closed, self.read_upto = True, self.tell(); super().close()
class Transport(urllib.request.BaseHandler):
    """A fake transport for a real opener chain: routes map URL -> (code, location, body) or an exception."""
    handler_order = 100
    def __init__(self, routes): self.routes, self.log, self.bodies = routes, [], []
    def _open(self, req):
        self.log.append(req.full_url)
        r = self.routes[req.full_url]
        if isinstance(r, BaseException):
            raise r
        code, loc, body = r
        h = Message(); h["Content-Type"] = "text/plain"
        if loc:
            h["Location"] = loc
        body = body if isinstance(body, Tracked) else Tracked(body)
        self.bodies.append(body)
        resp = urllib.response.addinfourl(body, h, req.full_url, code)
        resp.msg = "x"
        return resp
    http_open = https_open = _open
def real(routes, **kw):
    f = HttpFetcher(**{"interval_s": 0.0, "sleep": lambda s: None, **kw})
    t = Transport(routes)
    f.opener = urllib.request.build_opener(NoRedirect(), t)
    return f, t
RX = "https://x.test/robots.txt"
NONE = (404, None, b"")
def test_default_opener_does_not_follow_redirects():
    handlers = HttpFetcher().opener.handlers
    assert any(isinstance(h, NoRedirect) for h in handlers)
    assert not any(isinstance(h, urllib.request.HTTPRedirectHandler) and not isinstance(h, NoRedirect) for h in handlers)
def test_a_redirect_is_followed_by_hand_and_paced():
    t, slept = [0.0], []
    def sleep(s):
        slept.append(s); t[0] += s
    f, tr = real({RX: NONE, "https://x.test/a": (302, "/b", b"junk"), "https://x.test/b": (200, None, b"%PDF-1")},
                 interval_s=2.0, clock=lambda: t[0], sleep=sleep)
    r = f.get("https://x.test/a", max_bytes=10)
    assert r.status == 200 and r.body == b"%PDF-1" and r.final_host == "x.test"
    assert tr.log == [RX, "https://x.test/a", "https://x.test/b"]
    assert slept == [2.0, 2.0]                                   # robots, a, b: each after the interval
    assert all(b.was_closed for b in tr.bodies)
def test_redirect_to_another_scheme_is_refused():
    for target in ("ftp://x.test/a", "file:///etc/hosts"):
        f, tr = real({RX: NONE, "https://x.test/a": (302, target, b"")})
        with pytest.raises(FetchError) as e:
            f.get("https://x.test/a", max_bytes=10)
        assert e.value.kind == "scheme"
        assert tr.log == [RX, "https://x.test/a"] and all(b.was_closed for b in tr.bodies)
def test_redirect_target_is_checked_against_its_robots_txt():
    cdn = "https://cdn.example.net/robots.txt"
    f, tr = real({RX: NONE, "https://x.test/a": (301, "https://cdn.example.net/private/a.pdf", b""),
                  "https://x.test/b": (301, "https://cdn.example.net/a.pdf", b""),
                  cdn: (200, None, b"User-agent: *\nDisallow: /private/\n"),
                  "https://cdn.example.net/a.pdf": (200, None, b"%PDF-")})
    with pytest.raises(FetchError) as e:
        f.get("https://x.test/a", max_bytes=10)
    assert e.value.kind == "robots"
    assert f.get("https://x.test/b", max_bytes=10).status == 200
    assert tr.log.count(cdn) == 1 and "https://cdn.example.net/private/a.pdf" not in tr.log
def test_six_redirects_are_too_many():
    routes = {RX: NONE}
    for i in range(8):
        routes[f"https://x.test/{i}"] = (302, f"/{i + 1}", b"")
    f, tr = real(routes)
    with pytest.raises(FetchError) as e:
        f.get("https://x.test/0", max_bytes=10)
    assert e.value.kind == "connection"
    assert len(tr.log) == 1 + 6                                  # robots, the first URL and five followed hops
    routes["https://x.test/5"] = (200, None, b"%PDF-")
    f, tr = real(routes)
    assert f.get("https://x.test/0", max_bytes=10).status == 200 # exactly five redirects are allowed
def test_a_redirect_body_is_not_read_and_the_response_closed():
    big = Tracked(b"z" * 5_000_000)
    f, tr = real({RX: NONE, "https://x.test/r": (302, "https://x.test/ok", big), "https://x.test/ok": (200, None, b"%PDF")})
    f.get("https://x.test/r", max_bytes=10)
    assert big.read_upto == 0 and big.was_closed
def test_a_self_redirecting_robots_txt_allows_all_after_one_request():
    f, tr = real({RX: (301, RX, b""), "https://x.test/a": (200, None, b"%PDF")})
    assert f.get("https://x.test/a", max_bytes=10).status == 200
    assert tr.log == [RX, "https://x.test/a"]
def test_redirect_hops_share_the_deadline():
    t = [0.0]
    class Slow(Tracked):
        def read(self, n=-1):
            t[0] += 200.0; return super().read(n)
        read1 = read
    f, tr = real({RX: NONE, "https://x.test/a": (302, "/b", b""), "https://x.test/b": (200, None, Slow(b"%PDF-" + bytes(200_000)))},
                 clock=lambda: t[0])
    with pytest.raises(FetchError) as e:
        f.get("https://x.test/a", max_bytes=1_000_000)
    assert e.value.kind == "timeout"
def test_every_other_failure_is_a_fetch_error():
    for exc in (http.client.BadStatusLine("x"), http.client.IncompleteRead(b"a"), http.client.LineTooLong("l"),
                ValueError("v"), UnicodeEncodeError("ascii", "é", 0, 1, "no")):
        f, tr = real({RX: NONE, "https://x.test/b": exc})
        with pytest.raises(FetchError) as e:
            f.get("https://x.test/b", max_bytes=10)
        assert e.value.kind == "connection" and e.value.__cause__ is None
def test_a_failure_while_reading_is_a_fetch_error():
    class Bad(Resp):
        def read(self, n=-1): raise http.client.IncompleteRead(b"a")
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Bad(b"")})
    with pytest.raises(FetchError) as e:
        f.get(A, max_bytes=10)
    assert e.value.kind == "connection"
def test_unreadable_or_unsafe_urls_are_refused_before_anything_opens():
    f, o = fetcher({})
    for u in ("https://[bad/x", "https://x.test:abc/x", "https://user:pw@x.test/a", "https://user@x.test/a",
              "https://:80/a", "https:///a", "not a url"):
        with pytest.raises(FetchError) as e:
            f.get(u, max_bytes=10)
        assert e.value.kind == "scheme", u
    assert o.seen == []
def test_robots_url_and_cache_key_use_host_and_port_only():
    r8 = "https://x.test:8443/robots.txt"
    f, o = fetcher({r8: Resp(b"", "text/plain", r8), "https://x.test:8443/a": Resp(b"%PDF", url="https://x.test:8443/a"),
                    "https://x.test:8443/b": Resp(b"%PDF", url="https://x.test:8443/b")})
    f.get("https://x.test:8443/a", max_bytes=10); f.get("https://x.test:8443/b", max_bytes=10)
    assert [u for u, _, _ in o.seen] == [r8, "https://x.test:8443/a", "https://x.test:8443/b"]
def test_the_deadline_is_enforced_inside_reads_and_on_an_empty_body():
    t = [0.0]
    class Clocked(Resp):
        def read1(self, n=-1):
            t[0] += 400.0; return self._buf.read(n)
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Clocked(b"")}, clock=lambda: t[0])
    with pytest.raises(FetchError) as e:
        f.get(A, max_bytes=10)
    assert e.value.kind == "timeout"
    t[0] = 0.0
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Resp(b"%PDF-", on_read=lambda: None)}, clock=lambda: t[0])
    class SlowOpen(Opener):
        def open(self, req, timeout=None):
            r = super().open(req, timeout)
            if req.full_url == A:
                t[0] += 400.0
            return r
    f.opener = SlowOpen({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Resp(b"%PDF-")})
    with pytest.raises(FetchError) as e:
        f.get(A, max_bytes=10)
    assert e.value.kind == "timeout"                             # open() itself used up the deadline
def test_each_read_is_given_the_time_that_is_left():
    t, settings = [0.0], []
    class Sock:
        def settimeout(self, s): settings.append(s)
    class R(Resp):
        def __init__(self, *a, **k):
            super().__init__(*a, **k); self.fp = type("F", (), {"raw": type("W", (), {"_sock": Sock()})()})()
        def read(self, n=-1):
            t[0] += 100.0; return super().read(n)
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: R(b"%PDF-" + bytes(200_000))}, clock=lambda: t[0],
                   deadline_s=150.0)
    with pytest.raises(FetchError):
        f.get(A, max_bytes=1_000_000)
    assert settings == [60.0, 50.0]                              # 150 s allowed: 150 left, then 50 left
def test_responses_and_errors_are_closed_and_a_timeout_is_not_retried():
    closed = []
    class C(Resp):
        def __exit__(self, *exc): closed.append(1); return False
    class E(urllib.error.HTTPError):
        def close(self): closed.append(2); super().close()
    f, o = fetcher({ROBOTS: C(b"", "text/plain", ROBOTS), A: C(b"%PDF-"), B: E(B, 500, "s", Message(), None)})
    f.get(A, max_bytes=10); f.get(B, max_bytes=10)
    assert closed == [1, 1, 2]
    f, o = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: TimeoutError()})
    with pytest.raises(FetchError):
        f.get(A, max_bytes=10)
    assert [u for u, _, _ in o.seen] == [ROBOTS, A]              # one request, no retry
def test_a_malformed_redirect_location_is_a_scheme_refusal():
    for loc in ("//[bad/x", "http://[::1"):
        f, tr = real({RX: NONE, "https://x.test/a": (302, loc, b"")})
        with pytest.raises(FetchError) as e:
            f.get("https://x.test/a", max_bytes=10)
        assert e.value.kind == "scheme" and e.value.__cause__ is None
def test_every_hop_is_opened_with_the_time_that_is_left():
    t = [0.0]
    class Adv(Resp):
        def __init__(self, *a, adv=0.0, **k):
            super().__init__(*a, **k); self.adv = adv
        def read(self, n=-1):
            t[0] += self.adv; return super().read(n)
    b = "https://example.org/b"
    redirect = Resp(b"", "text/plain", A, status=302); redirect.headers["Location"] = b
    f, o = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: redirect, b: Resp(b"%PDF-", url=b)},
                   clock=lambda: t[0])
    class Timing(Opener):
        def open(self, req, timeout=None):
            if req.full_url == A:
                t[0] += 280.0
            return super().open(req, timeout)
    t2 = Timing(o.routes); f.opener = t2
    f.get(A, max_bytes=10)
    assert [x[2] for x in t2.seen] == [60.0, 60.0, 20.0]
def test_no_name_lookups_in_corpus_tests():
    import socket
    with pytest.raises(RuntimeError):
        socket.getaddrinfo("example.org", 443)
def test_a_body_read_in_many_small_pieces_is_whole_and_bytes():
    class Trickle(Resp):
        def read(self, n=-1):
            return self._buf.read(min(n, 3) if n and n > 0 else 3)
    body = b"%PDF-1.7 " + bytes(range(256)) * 4
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Trickle(body)})
    got = f.get(A, max_bytes=len(body))
    assert got.body == body and type(got.body) is bytes and not got.truncated
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: Trickle(body)})
    got = f.get(A, max_bytes=10)
    assert got.body == body[:10] and type(got.body) is bytes and got.truncated
def gz(body, encoding="gzip"):
    r = Resp(gzip.compress(body) if encoding != "deflate" else zlib.compress(body))
    r.headers["Content-Encoding"] = encoding
    return r
def raw_enc(data, encoding):
    r = Resp(data)
    r.headers["Content-Encoding"] = encoding
    return r
def test_gzip_is_asked_for_and_inflated():
    seen = []
    class Seeing(Opener):
        def open(self, req, timeout=None):
            seen.append(req.get_header("Accept-encoding"))
            return super().open(req, timeout)
    o = Seeing({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: gz(b"<OAI-PMH>record</OAI-PMH>")})
    f = HttpFetcher(opener=o, interval_s=0.0, sleep=lambda s: None)
    assert f.get(A, max_bytes=100) == FetchResult(200, "application/pdf", b"<OAI-PMH>record</OAI-PMH>", "example.org", False)
    assert seen == ["gzip, deflate", "gzip, deflate"]
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: gz(b"<x/>", encoding="deflate")})
    assert f.get(A, max_bytes=100).body == b"<x/>"
def test_the_size_cap_applies_to_the_inflated_body():
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: gz(b"x" * 10_000)})
    assert f.get(A, max_bytes=100) == FetchResult(200, "application/pdf", b"x" * 100, "example.org", True)
@pytest.mark.parametrize("resp", [gz(b"abc", encoding="br"), Resp(b"\x1f\x8b not gzip")])
def test_unknown_or_broken_encodings_are_connection_errors(resp):
    if resp.headers.get("Content-Encoding") is None:
        resp.headers["Content-Encoding"] = "gzip"
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: resp})
    with pytest.raises(FetchError) as e:
        f.get(A, max_bytes=100)
    assert e.value.kind == "connection"
def test_a_body_cut_on_the_wire_is_truncated():
    noise = random.Random(7).randbytes(2000)
    resp = gz(noise)
    assert len(resp._buf.getvalue()) > 100
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: resp})
    assert f.get(A, max_bytes=100).truncated is True
def test_a_zero_bomb_is_inflated_in_small_chunks():
    bomb = gz(b"\0" * 60_000_000)
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: bomb})
    tracemalloc.start()
    try:
        got = f.get(A, max_bytes=100)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert got.body == b"\0" * 100 and got.truncated is True
    assert peak < 10_000_000
def test_inflation_is_under_the_deadline(monkeypatch):
    t = [0.0]
    real = zlib.decompressobj
    class Slow:
        def __init__(self, *a):
            self._d = real(*a)
        def decompress(self, data, n):
            t[0] += 1000.0
            return self._d.decompress(data, n)
        def __getattr__(self, name):
            return getattr(self._d, name)
    monkeypatch.setattr(zlib, "decompressobj", lambda *a: Slow(*a))
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: gz(b"x" * 1000)}, clock=lambda: t[0])
    with pytest.raises(FetchError) as e:
        f.get(A, max_bytes=100)
    assert e.value.kind == "timeout"
@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
def test_an_empty_body_with_an_encoding_is_empty(encoding):
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: raw_enc(b"", encoding)})
    got = f.get(A, max_bytes=100)
    assert got.body == b"" and got.truncated is False
def test_a_stream_missing_its_end_mark_is_a_connection_error():
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: raw_enc(gzip.compress(b"hello " * 100)[:-10], "gzip")})
    with pytest.raises(FetchError) as e:
        f.get(A, max_bytes=10_000)
    assert e.value.kind == "connection"
@pytest.mark.parametrize("encoding", ["x-gzip", " GZip ", "identity", "IDENTITY"])
def test_other_spellings_of_the_encoding(encoding):
    body = b"<x/>"
    data = body if encoding.strip().lower() == "identity" else gzip.compress(body)
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS), A: raw_enc(data, encoding)})
    assert f.get(A, max_bytes=100).body == body
def test_a_second_gzip_member_is_a_connection_error():
    f, _ = fetcher({ROBOTS: Resp(b"", "text/plain", ROBOTS),
                    A: raw_enc(gzip.compress(b"one") + gzip.compress(b"two"), "gzip")})
    with pytest.raises(FetchError) as e:
        f.get(A, max_bytes=100)
    assert e.value.kind == "connection"


# PubMed Central: only its OAI-PMH service, and only outside 05:00 to 21:00 US Eastern on weekdays
from types import SimpleNamespace
from table_check.corpus.fetch import OffHoursOnly, is_ncbi_host, ncbi_may_be_asked, us_eastern
OAI = "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/?verb=GetRecord&identifier=oai:pubmedcentral.nih.gov:1&metadataPrefix=pmc"
PMC_ROBOTS = "https://pmc.ncbi.nlm.nih.gov/robots.txt"
PMC_PAGE = "https://pmc.ncbi.nlm.nih.gov/articles/PMC1/pdf/"
MONDAY_DAY = datetime(2026, 12, 14, 18, 30, tzinfo=timezone.utc)       # 13:30 Eastern, a Monday
MONDAY_NIGHT = datetime(2026, 12, 15, 2, 30, tzinfo=timezone.utc)      # 21:30 Eastern
SATURDAY = datetime(2026, 12, 19, 17, 0, tzinfo=timezone.utc)          # noon Eastern


def test_us_eastern_follows_daylight_time():
    assert us_eastern(MONDAY_DAY) == datetime(2026, 12, 14, 13, 30)
    assert us_eastern(datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)) == datetime(2026, 7, 1, 8, 0)
    assert us_eastern(datetime(2026, 3, 8, 6, 59, tzinfo=timezone.utc)) == datetime(2026, 3, 8, 1, 59)
    assert us_eastern(datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc)) == datetime(2026, 3, 8, 3, 0)
    assert us_eastern(datetime(2026, 11, 1, 5, 59, tzinfo=timezone.utc)) == datetime(2026, 11, 1, 1, 59)
    assert us_eastern(datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)) == datetime(2026, 11, 1, 1, 0)
    with pytest.raises(ValueError):
        us_eastern(datetime(2026, 12, 14, 12, 0))


def test_ncbi_hours():
    assert not ncbi_may_be_asked(MONDAY_DAY)
    assert ncbi_may_be_asked(MONDAY_NIGHT) and ncbi_may_be_asked(SATURDAY)
    assert ncbi_may_be_asked(datetime(2026, 12, 15, 9, 59, tzinfo=timezone.utc))        # 04:59 Eastern
    assert not ncbi_may_be_asked(datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc))    # 05:00
    assert not ncbi_may_be_asked(datetime(2026, 12, 15, 1, 59, tzinfo=timezone.utc))    # 20:59
    assert ncbi_may_be_asked(datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc))         # 21:00
    assert is_ncbi_host("pmc.ncbi.nlm.nih.gov") and is_ncbi_host("WWW.NCBI.NLM.NIH.GOV.")
    assert not is_ncbi_host("ncbi.nlm.nih.gov.example.org") and not is_ncbi_host(None)


def test_pubmed_central_is_not_asked_in_weekday_hours():
    f, o = fetcher({}, utc_now=lambda: MONDAY_DAY)
    with pytest.raises(OffHoursOnly):
        f.get(OAI, max_bytes=100)
    assert o.seen == []                                     # not even its robots.txt


def test_pubmed_central_oai_is_asked_at_night_and_at_weekends():
    for moment in (MONDAY_NIGHT, SATURDAY):
        f, o = fetcher({PMC_ROBOTS: Resp(b"User-agent: *\nAllow: /api/\n", "text/plain", PMC_ROBOTS),
                        OAI: Resp(b"<OAI-PMH/>", "text/xml", OAI)}, utc_now=lambda m=moment: m)
        assert f.get(OAI, max_bytes=100).body == b"<OAI-PMH/>"
        assert [u for u, _, _ in o.seen] == [PMC_ROBOTS, OAI]


def test_other_pubmed_central_pages_are_never_asked():
    for moment in (MONDAY_DAY, SATURDAY):
        f, o = fetcher({}, utc_now=lambda m=moment: m)
        with pytest.raises(FetchError) as e:
            f.get(PMC_PAGE, max_bytes=100)
        assert e.value.kind == "not_allowed" and o.seen == []


def test_a_redirect_to_pubmed_central_is_refused():
    f, tr = real({RX: NONE, "https://x.test/a.pdf": (302, PMC_PAGE, b"")}, utc_now=lambda: SATURDAY)
    with pytest.raises(FetchError) as e:
        f.get("https://x.test/a.pdf", max_bytes=10)
    assert e.value.kind == "not_allowed" and tr.log == [RX, "https://x.test/a.pdf"]


def test_a_pdf_link_to_pubmed_central_is_refused_without_a_request(tmp_path):
    from table_check.corpus.download import download_one
    f, o = fetcher({}, utc_now=lambda: SATURDAY)
    marker = download_one(SimpleNamespace(paper_id="W1", pdf_url=PMC_PAGE), f, tmp_path)
    assert marker["outcome"] == "fetch_error:not_allowed" and o.seen == []
    assert not (tmp_path / "pdf").exists()


def test_the_weekday_is_the_eastern_one():
    assert not ncbi_may_be_asked(datetime(2026, 12, 19, 1, 0, tzinfo=timezone.utc))    # Friday 20:00 Eastern
    assert ncbi_may_be_asked(datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc))        # Sunday 20:00 Eastern


@pytest.mark.parametrize("url", [
    "https://pmc.ncbi.nlm.nih.gov。/articles/PMC1/pdf/",            # ideographic full stop
    "https://pmc.ncbi.nlm.nih.gov．/articles/PMC1/pdf/",            # fullwidth full stop
    "https://pmc.ncbi.nlm.nih.gov%2e/articles/PMC1/pdf/",
    "https://130.14.29.110/articles/PMC1/pdf/",
    "https://[::ffff:130.14.29.110]/articles/PMC1/pdf/",
    "https://ex_ample.org/a.pdf",
    "https://2182552942/articles/PMC1/pdf/",                        # decimal
    "https://0x820e1d6e/articles/PMC1/pdf/",                        # hex
    "https://130.14.29.0x6e/articles/PMC1/pdf/",                    # mixed
    "https://130.3677550/articles/PMC1/pdf/",                       # partial
    "https://1.2.3.4./a",                                           # address with a trailing dot
    "https://0177.0.0.1/a",                                         # octal
    "https://127.1/a",                                              # short form
    "https://0X820E1D6E/a",                                         # hex in capitals
])
def test_hosts_that_are_not_plain_names_are_refused_before_anything_opens(url):
    f, o = fetcher({}, utc_now=lambda: SATURDAY)
    with pytest.raises(FetchError) as e:
        f.get(url, max_bytes=100)
    assert e.value.kind == "host" and o.seen == []


@pytest.mark.parametrize("url", [
    "https://123.com/a.pdf", "https://xn--bcher-kva.example/a.pdf", "https://api.openalex.org/works",
    "https://1.2.example.org/a.pdf"])
def test_numeric_looking_names_and_punycode_hosts_are_accepted(url):
    host = url.split("/")[2]
    f, o = fetcher({f"https://{host}/robots.txt": Resp(b"", "text/plain", f"https://{host}/robots.txt"),
                    url: Resp(b"%PDF-1", url=url)})
    assert f.get(url, max_bytes=100).status == 200


def test_a_wrong_scheme_keeps_its_own_kind():
    f, o = fetcher({})
    with pytest.raises(FetchError) as e:
        f.get("ftp://x.test/a", max_bytes=100)
    assert e.value.kind == "scheme" and o.seen == []


@pytest.mark.parametrize("path", [
    "/api/oai/../articles/PMC1/", "/api/oai/%2e%2e/articles/", "/api/oai/v1/mh/;/../../articles/",
    "/api/oai/v1%2fmh/", "/api/oai/v1\\mh/", "/api/oai/./v1/", "/api/oai//v1/", "/api/oai",
    "/API/OAI/v1/mh/", "//api/oai/v1/mh/",
])
def test_only_plain_oai_paths_are_asked(path):
    f, o = fetcher({}, utc_now=lambda: SATURDAY)
    with pytest.raises(FetchError) as e:
        f.get("https://pmc.ncbi.nlm.nih.gov" + path + "?verb=Identify", max_bytes=100)
    assert e.value.kind == "not_allowed" and o.seen == []


def test_the_old_pubmed_central_host_is_covered():
    f, o = fetcher({}, utc_now=lambda: SATURDAY)
    with pytest.raises(FetchError) as e:
        f.get("https://www.pubmedcentral.nih.gov/picrender.fcgi?artid=1", max_bytes=100)
    assert e.value.kind == "not_allowed" and o.seen == []


def test_a_daytime_refusal_leaves_no_marker(tmp_path):
    from table_check.calib.sources import fetch_key
    from table_check.corpus.download import download_one
    f, o = fetcher({}, utc_now=lambda: MONDAY_DAY)
    with pytest.raises(OffHoursOnly):
        fetch_key("W1", "PMC1", f, tmp_path)
    f2, tr = real({RX: NONE, "https://x.test/a.pdf": (302, OAI, b"")}, utc_now=lambda: MONDAY_DAY)
    with pytest.raises(OffHoursOnly):
        download_one(SimpleNamespace(paper_id="W2", pdf_url="https://x.test/a.pdf"), f2, tmp_path)
    assert o.seen == [] and tr.log == [RX, "https://x.test/a.pdf"]
    assert list(tmp_path.rglob("*")) == []                  # no key or download marker for a resume to trust
