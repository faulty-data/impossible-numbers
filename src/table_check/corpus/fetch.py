"""The one fetcher interface, its scripted fake, and the request pacer."""
from __future__ import annotations

import http.client
import ipaddress
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from datetime import time as clock_time
from typing import Protocol

from table_check import __version__

USER_AGENT = f"table-check/{__version__} (corpus tool for academic research)"

FETCH_ERROR_KINDS = ("not_scripted", "scheme", "host", "robots", "timeout", "connection", "not_allowed")

# PubMed Central (NCBI) allows automated retrieval only through its listed services; the one this
# project uses is OAI-PMH under /api/oai/. Any other NCBI page (or the old pubmedcentral.nih.gov
# host) is refused before a request is made, and NCBI is asked only outside 05:00 to 21:00 US
# Eastern on weekdays (its request for scripts), enforced here for every request rather than left
# to whoever starts a run. Hosts are plain ASCII names whose last label starts with a letter (as
# every top-level domain does): an address written as numbers in any spelling a resolver reads as
# one, or a name with other characters (which the resolver would map to ASCII), is refused for
# every host, as fetch error kind "host".
NCBI_DOMAINS = ("ncbi.nlm.nih.gov", "pubmedcentral.nih.gov")
NCBI_ALLOWED_PATH = re.compile(r"/api/oai/(?:[A-Za-z0-9_-]+/?)*")   # no dots, escapes or separators
_HOST_NAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)*[a-z](?:[a-z0-9-]*[a-z0-9])?\.?")
NCBI_QUIET_START, NCBI_QUIET_END = 5, 21      # US Eastern hours, weekdays, when NCBI is not asked


class OffHoursOnly(Exception):
    """A request to PubMed Central during US Eastern weekday hours (05:00 to 21:00)."""


def is_ncbi_host(host: str | None) -> bool:
    host = (host or "").lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in NCBI_DOMAINS)


def _plain_host_name(host: str) -> bool:
    """An ASCII name of letters, digits, hyphens and dots, and not an address written as numbers."""
    if not _HOST_NAME.fullmatch(host.lower()):
        return False
    try:
        ipaddress.ip_address(host.rstrip("."))
    except ValueError:
        return True
    return False


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7, weeks=n - 1)


def us_eastern(moment: datetime) -> datetime:
    """The US Eastern wall-clock time of an aware moment (daylight time from the second Sunday of
    March at 2:00 to the first Sunday of November at 2:00, the rule since 2007), without a zone."""
    if moment.tzinfo is None:
        raise ValueError("an aware time is needed")
    utc = moment.astimezone(timezone.utc)
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), clock_time(7), timezone.utc)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), clock_time(6), timezone.utc)
    offset = 4 if start <= utc < end else 5
    return (utc - timedelta(hours=offset)).replace(tzinfo=None)


def ncbi_may_be_asked(moment: datetime) -> bool:
    """False on weekdays from 05:00 to 21:00 US Eastern; true otherwise, weekends all day."""
    local = us_eastern(moment)
    return local.weekday() >= 5 or not (NCBI_QUIET_START <= local.hour < NCBI_QUIET_END)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class FetchResult:
    status: int
    content_type: str | None
    body: bytes
    final_host: str | None
    truncated: bool = False


class FetchError(Exception):
    def __init__(self, kind: str):
        if kind not in FETCH_ERROR_KINDS:
            raise ValueError(f"unknown fetch error kind: {kind!r}")
        super().__init__(kind)
        self.kind = kind


class Fetcher(Protocol):
    def get(self, url: str, *, max_bytes: int) -> FetchResult: ...


class FakeFetcher:
    """Replays scripted answers by URL and records every URL asked for."""

    def __init__(self, responses: dict):
        self.responses = dict(responses)
        self.requested: list[str] = []

    def get(self, url: str, *, max_bytes: int) -> FetchResult:
        self.requested.append(url)
        if url not in self.responses:
            raise FetchError("not_scripted")
        r = self.responses[url]
        if isinstance(r, FetchError):
            raise r
        if len(r.body) > max_bytes:
            return FetchResult(r.status, r.content_type, r.body[:max_bytes], r.final_host, truncated=True)
        return r


class Pacer:
    """Keeps at least interval_s between the end of one wait and the end of the next."""

    def __init__(self, interval_s: float, clock=time.monotonic, sleep=time.sleep):
        self.interval_s = interval_s
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            due = self._last + self.interval_s
            now = self._clock()
            if now < due:
                self._sleep(due - now)
        self._last = self._clock()


MAX_REDIRECTS = 5
INFLATE_CHUNK = 65_536
REDIRECT_CODES = (301, 302, 303, 307, 308)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hands a 3xx answer back as a result; redirects are followed by hand, hop by hop."""

    def http_error_301(self, req, fp, code, msg, headers):
        return fp

    http_error_302 = http_error_303 = http_error_307 = http_error_308 = http_error_301


class HttpFetcher:
    """The real fetcher: paced, size-capped, robots.txt obeyed for every hop, never retries."""

    def __init__(self, interval_s: float = 2.0, timeout_s: float = 60.0, deadline_s: float = 300.0,
                 opener=None, clock=time.monotonic, sleep=time.sleep, utc_now=_utc_now):
        self.utc_now = utc_now
        self.timeout_s = timeout_s
        self.deadline_s = deadline_s
        self.clock = clock
        self.pacer = Pacer(interval_s, clock, sleep)
        self.opener = opener if opener is not None else urllib.request.build_opener(NoRedirect())
        self._robots: dict = {}

    def check_allowed(self, url: str) -> None:
        try:
            parts = urllib.parse.urlsplit(url)
            host, port = parts.hostname, parts.port
            userinfo = parts.username is not None or parts.password is not None
        except ValueError:
            raise FetchError("scheme") from None
        if parts.scheme not in ("http", "https") or not host or userinfo:
            raise FetchError("scheme")
        if not _plain_host_name(host):
            raise FetchError("host")
        if is_ncbi_host(host):
            if not NCBI_ALLOWED_PATH.fullmatch(parts.path or "/"):
                raise FetchError("not_allowed")
            if not ncbi_may_be_asked(self.utc_now()):
                raise OffHoursOnly("PubMed Central is asked only outside 05:00 to 21:00 US Eastern "
                                   "on weekdays; run this again then")
        key = (parts.scheme, host, port)
        if key not in self._robots:
            self._robots[key] = "refused"            # holds while the file is being read
            self._robots[key] = self._read_robots(parts.scheme, host, port)
        parser = self._robots[key]
        if parser == "refused" or not parser.can_fetch(USER_AGENT, url):
            raise FetchError("robots")

    def _read_robots(self, scheme: str, host: str, port):
        """A parser (allow-all when the file is unavailable), or "refused"."""
        shown = f"[{host}]" if ":" in host else host
        if port is not None:
            shown += f":{port}"
        parser = urllib.robotparser.RobotFileParser()
        try:
            result = self._request(f"{scheme}://{shown}/robots.txt", 512_000, follow=False)
        except FetchError:
            return "refused"
        if result.status == 200:
            parser.parse(result.body.decode("utf-8", "replace").splitlines())
            return parser
        if result.status < 500:
            parser.parse([])
            return parser
        return "refused"

    def get(self, url: str, *, max_bytes: int) -> FetchResult:
        self.check_allowed(url)
        return self._request(url, max_bytes)

    def _left(self, start: float) -> float:
        left = self.deadline_s - (self.clock() - start)
        if left <= 0:
            raise FetchError("timeout")
        return left

    @staticmethod
    def _set_socket_timeout(resp, seconds: float) -> None:
        for path in (("fp", "raw", "_sock"), ("fp", "_sock"), ("raw", "_sock")):
            obj = resp
            try:
                for name in path:
                    obj = getattr(obj, name)
                obj.settimeout(seconds)
                return
            except AttributeError:
                continue

    def _request(self, url: str, max_bytes: int, follow: bool = True) -> FetchResult:
        start = None
        current = url
        hops = 0
        while True:
            self.pacer.wait()
            if start is None:
                start = self.clock()
            else:
                self._left(start)
            result, location = self._one(current, max_bytes, start)
            if location is None or not follow:
                return result
            hops += 1
            if hops > MAX_REDIRECTS:
                raise FetchError("connection")
            try:
                current = urllib.parse.urljoin(current, location)
            except ValueError:
                raise FetchError("scheme") from None
            self.check_allowed(current)

    def _inflate(self, body: bytes, encoding, max_bytes: int, wire_capped: bool, start: float):
        """(body, truncated): as sent (identity) or inflated in chunks, never past max_bytes + 1 bytes."""
        name = (encoding or "identity").strip().lower()
        if name == "identity":
            return body[:max_bytes], len(body) > max_bytes
        if name not in ("gzip", "x-gzip", "deflate"):
            raise FetchError("connection")
        if not body:
            return b"", False
        inflater = zlib.decompressobj(32 + zlib.MAX_WBITS)
        out = bytearray()
        data = body
        try:
            while True:
                chunk = inflater.decompress(data, INFLATE_CHUNK)
                out.extend(chunk)
                self._left(start)
                if inflater.eof or len(out) > max_bytes:
                    break
                data = inflater.unconsumed_tail
                if not data and len(chunk) < INFLATE_CHUNK:
                    break
        except zlib.error:
            raise FetchError("connection") from None
        if inflater.eof and inflater.unused_data:
            raise FetchError("connection")
        if not inflater.eof and not wire_capped and len(out) <= max_bytes:
            raise FetchError("connection")
        truncated = len(out) > max_bytes or (wire_capped and not inflater.eof)
        return bytes(out[:max_bytes]), truncated

    def _one(self, url: str, max_bytes: int, start: float):
        """One request. Returns (result, redirect location or None)."""
        try:
            request = urllib.request.Request(url, headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/pdf, application/json;q=0.9, */*;q=0.1",
                "Accept-Encoding": "gzip, deflate",
            })
            with self.opener.open(request, timeout=min(self.timeout_s, self._left(start))) as resp:
                self._left(start)
                if resp.status in REDIRECT_CODES and resp.headers.get("Location"):
                    return (FetchResult(resp.status, None, b"", urllib.parse.urlsplit(url).hostname, False),
                            resp.headers.get("Location").strip())
                read = getattr(resp, "read1", None) or resp.read
                body = bytearray()
                while True:
                    remaining = max_bytes + 1 - len(body)
                    if remaining <= 0:
                        break
                    self._set_socket_timeout(resp, min(self.timeout_s, self._left(start)))
                    chunk = read(min(65_536, remaining))
                    self._left(start)
                    if not chunk:
                        break
                    body.extend(chunk)
                wire_capped = len(body) > max_bytes
                body, truncated = self._inflate(bytes(body), resp.headers.get("Content-Encoding"),
                                                max_bytes, wire_capped, start)
                ctype = resp.headers.get_content_type() if resp.headers.get("Content-Type") else None
                final_host = urllib.parse.urlsplit(resp.geturl()).hostname
                return (FetchResult(resp.status, ctype, body, final_host, truncated),
                        None)
        except FetchError:
            raise
        except urllib.error.HTTPError as e:
            try:
                location = e.headers.get("Location") if e.code in REDIRECT_CODES and e.headers else None
                host = urllib.parse.urlsplit(url).hostname
            finally:
                try:
                    e.close()
                except Exception:
                    pass
            result = FetchResult(e.code, None, b"", host, False)
            return result, (location.strip() if location else None)
        except urllib.error.URLError as e:
            raise FetchError("timeout" if isinstance(e.reason, TimeoutError) else "connection") from None
        except TimeoutError:
            raise FetchError("timeout") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise FetchError("connection") from None


def make_fetcher() -> HttpFetcher:
    """The one place the commands get a real fetcher."""
    return HttpFetcher(interval_s=2.0, timeout_s=60.0, deadline_s=300.0)
