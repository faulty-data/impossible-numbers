"""The lead file format (schema 1) and its validator."""
from __future__ import annotations

import math
import re
from datetime import datetime
from decimal import Decimal

STEPS = ("sources", "recompute", "innocent", "odd_cell", "notices", "main_claim", "registry_data", "rank", "reread",
         "owner_page_check")
OPTIONAL_STEPS = ("outside_reader",)    # allowed in status, but not a step of the conveyor: the queue has no column
KINDS = ("impossible-as-printed", "claim-exceeds-own-test")
MAIN_CLAIM_PLACES = ("abstract", "conclusion", "title")
TOP_KEYS = ("schema", "id", "paper", "kind", "source_scan", "claims", "main_claim", "status", "protocol_version",
            "claim_results", "claims_sha256")

RECOMPUTED = ("stands", "fits", "cannot tell")
INNOCENT = ("clean", "blocked", "not tried")

# A sign is a hyphen or dash touching the number and not touching what is before it (so "0.84-1.69" is a range and
# "COVID-19" a name), or a true minus sign (U+2212), which may also stand a space away.
_NUMBER = re.compile(
    r"(?P<sign>(?<![\w.%])[-\u2010\u2011\u2012\u2013]|\u2212\s*)?"
    r"(?P<num>(?<!\d\.)(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?|(?<![\w.])\.\d+)")
_F_DF = re.compile(r"\bF\s*\(\s*$")      # in "F(2,117)" the comma parts two degrees of freedom, not thousands


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


def number_in_quote(value, quote) -> bool:
    """True when the number stands in the quote as printed, as a whole number and not part of a longer one."""
    if not _is_number(value) or not isinstance(quote, str):
        return False
    wanted = Decimal(value) if isinstance(value, int) else Decimal(repr(value))
    for m in _NUMBER.finditer(quote):
        parts = m["num"].split(",")
        if len(parts) > 1 and not _F_DF.search(quote[:m.start()]):
            parts = ["".join(parts)]
        for i, part in enumerate(parts):
            found = Decimal(part)
            if i == 0 and m["sign"]:
                found = found.copy_negate()
            if found == wanted:
                return True
    return False


def _text(v) -> bool:
    return isinstance(v, str) and v != ""


def _int(v, low: int, high: int | None = None) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= low and (high is None or v <= high)


def _field(problems: list, obj: dict, key: str, path: str, ok, expected: str) -> None:
    """Add a problem naming path.key when the key is absent or its value fails ok()."""
    name = f"{path}.{key}" if path else key
    if key not in obj:
        problems.append(f"{name} is missing")
    elif not ok(obj[key]):
        problems.append(f"{name} must be {expected}")


def validate_lead(d: dict) -> list[str]:
    """Return the problems with a lead as plain sentences; an empty list means it is valid. Never raises."""
    if not isinstance(d, dict):
        return ["the lead must be a JSON object"]
    p: list[str] = [f"unknown top-level key {k!r}" for k in d if k not in TOP_KEYS]
    _field(p, d, "schema", "", lambda v: _int(v, 1, 1), "the number 1")
    _field(p, d, "id", "", lambda v: isinstance(v, str) and re.fullmatch(r"[a-z0-9-]+", v) is not None,
           "lower-case letters, digits and hyphens")
    _field(p, d, "kind", "", lambda v: v in KINDS, " or ".join(KINDS))
    _field(p, d, "source_scan", "", _text, "a non-empty string")
    if "protocol_version" in d:
        _field(p, d, "protocol_version", "", _text, "a non-empty string")
    _field(p, d, "paper", "", lambda v: isinstance(v, dict), "an object")
    if isinstance(d.get("paper"), dict):
        _paper(p, d["paper"])
    _field(p, d, "claims", "", lambda v: isinstance(v, list) and len(v) > 0, "a non-empty list")
    if isinstance(d.get("claims"), list):
        for i, claim in enumerate(d["claims"]):
            _claim(p, claim, f"claims[{i}]")
    _field(p, d, "main_claim", "", lambda v: v is None or isinstance(v, dict), "an object or null")
    main = d.get("main_claim")
    if isinstance(main, dict):
        _field(p, main, "where", "main_claim", lambda v: v in MAIN_CLAIM_PLACES, "abstract, conclusion or title")
        _field(p, main, "quote", "main_claim", _text, "a non-empty string")
    _field(p, d, "status", "", lambda v: isinstance(v, dict), "an object")
    if isinstance(d.get("status"), dict):
        _status(p, d["status"])
    if "claim_results" in d:
        _claim_results(p, d["claim_results"], d.get("claims"))
    return p


def _claim_results(p: list, results, claims) -> None:
    """What the code steps found for each claim, in the order of the claims."""
    if not isinstance(results, list) or not isinstance(claims, list) or len(results) != len(claims):
        p.append("claim_results must be a list with one entry for each claim")
        return
    for i, entry in enumerate(results):
        path = f"claim_results[{i}]"
        if not isinstance(entry, dict):
            p.append(f"{path} must be an object")
            continue
        before = len(p)
        _field(p, entry, "recompute", path, lambda v: v in RECOMPUTED, ", ".join(RECOMPUTED))
        _field(p, entry, "why", path, _text, "a non-empty string")
        _field(p, entry, "innocent", path, lambda v: v in INNOCENT, ", ".join(INNOCENT))
        for key in ("blocking", "would_fit_if", "not_tried_by_code"):
            _field(p, entry, key, path, lambda v: isinstance(v, list) and all(map(_text, v)),
                   "a list of non-empty strings")
        if len(p) > before:
            continue
        if (entry["recompute"] == "stands") == (entry["innocent"] == "not tried"):
            p.append(f'{path}.innocent must be "not tried" for a claim that does not stand, and only then')
        if (entry["innocent"] == "blocked") != bool(entry["blocking"]):
            p.append(f'{path}.blocking must name a reading when innocent is "blocked", and only then')


def _paper(p: list, paper: dict) -> None:
    for key, ok, expected in (
        ("doi", lambda v: isinstance(v, str) and v.startswith("10."), 'a string starting "10."'),
        ("pmcid", lambda v: v is None or (isinstance(v, str) and re.fullmatch(r"PMC[0-9]+", v) is not None),
         '"PMC" and digits, or null'),
        ("licence", lambda v: v is None or isinstance(v, str), "a string or null"),
        ("year", lambda v: _int(v, 1900, 2100), "a whole number from 1900 to 2100"),
        ("journal", lambda v: isinstance(v, str), "a string"),
        ("citations", lambda v: v is None or _int(v, 0), "a whole number of 0 or more, or null"),
        ("countries", lambda v: isinstance(v, list) and all(isinstance(c, str) for c in v), "a list of strings"),
        ("registered_trial", lambda v: isinstance(v, bool), "true or false"),
    ):
        _field(p, paper, key, "paper", ok, expected)


def _claim(p: list, claim, path: str) -> None:
    if not isinstance(claim, dict):
        p.append(f"{path} must be an object")
        return
    _field(p, claim, "where", path, lambda v: isinstance(v, dict), "an object")
    where = claim.get("where")
    if isinstance(where, dict):
        _field(p, where, "section", f"{path}.where", _text, "a non-empty string")
        for key in ("row", "column"):
            _field(p, where, key, f"{path}.where", lambda v: v is None or isinstance(v, str), "a string or null")
        _field(p, where, "pdf_page", f"{path}.where", lambda v: v is None or _int(v, 1),
               "a whole number of 1 or more, or null")
    _field(p, claim, "quotes", path, lambda v: isinstance(v, list) and len(v) > 0 and all(map(_text, v)),
           "a non-empty list of non-empty strings")
    _field(p, claim, "rule", path, _text, "a non-empty string")
    _field(p, claim, "inputs", path, lambda v: isinstance(v, dict), "an object")
    quotes = claim.get("quotes") if isinstance(claim.get("quotes"), list) else []
    inputs = claim.get("inputs") if isinstance(claim.get("inputs"), dict) else {}
    for name, item in inputs.items():
        where_ = f"{path}.inputs[{name!r}]"
        if not isinstance(item, dict):
            p.append(f"{where_} must be an object")
            continue
        _field(p, item, "value", where_, _is_number, "a number")
        _field(p, item, "quote", where_, lambda v: _int(v, 0, len(quotes) - 1),
               "the position of one of this claim's quotes, counting from 0")
        value, index = item.get("value"), item.get("quote")
        if (_is_number(value) and _int(index, 0, len(quotes) - 1) and _text(quotes[index])
                and not number_in_quote(value, quotes[index])):
            p.append(f"{where_}.value is not printed in its quote (quote {index})")


def _is_time(v) -> bool:
    if not isinstance(v, str) or not re.match(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", v):
        return False
    try:
        datetime.fromisoformat(v)
    except ValueError:
        return False
    return True


def _status(p: list, status: dict) -> None:
    for step, entry in status.items():
        path = f"status[{step!r}]"
        if step not in STEPS + OPTIONAL_STEPS:
            p.append(f"{path} is not a known step name")
        elif not isinstance(entry, dict):
            p.append(f"{path} must be an object")
        else:
            by = "owner" if step == "owner_page_check" else "code"
            _field(p, entry, "result", path, _text, "a non-empty string")
            _field(p, entry, "at", path, _is_time, "an ISO date and time")
            _field(p, entry, "by", path, lambda v: v == by, f'"{by}"')


def claims_checksum(claims) -> str:
    """SHA-256 of the claims as the code steps saw them. `steps` saves it beside claim_results, and a later step can refuse a
    lead whose claims no longer give it: results worked out for other claims say nothing about these."""
    import hashlib
    import json
    return hashlib.sha256(json.dumps(claims, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
