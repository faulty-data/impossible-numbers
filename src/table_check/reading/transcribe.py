"""The transcribe run: each rendered page goes to two model readers, every reply is validated,
and every call is priced in a ledger under a hard budget stop.

Nothing in a reply is executed or followed: it is stored, then parsed by the strict loader.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..batch import _take_lock, _write_atomic
from ..llm.budget import Budget, BudgetStop, prompt_bound, worst_case_nano
from ..llm.client import ImageBlock, Request, is_rejection, request_sha256
from ..llm.ledger import CallLedger, CallRecord
from ..llm.prices import Usage, cost_nano
from ..model import table_to_dict
from .pages import TableInput, list_cut_tables, list_pages, page_text, png_size
from .prompts import (SYSTEM_IMAGE, SYSTEM_TEXT, paper_block, user_content_image, user_content_images,
                      user_content_text, user_content_texts)
from .reply import REPLY_SCHEMA, InvalidReply, parse_reply, parse_reply_full

class BatchNotCollected(ValueError):
    pass


_ATTEMPTS = 2
_ZERO = Usage(0, 0, 0, 0)
_BATCH_FAIL = "error:batch-"


@dataclass
class TranscribeSummary:
    tables: int = 0
    calls: int = 0
    written: dict = field(default_factory=lambda: {"a": 0, "b": 0})
    unreadable: dict = field(default_factory=lambda: {"a": 0, "b": 0})
    skipped_existing: int = 0
    spent_nano: int = 0
    planned_calls: int = 0
    worst_case_nano: int = 0
    stopped: str | None = None
    error: str | None = None
    batch_ids: list = field(default_factory=list)
    uncollected_batches: int = 0


def _json_text(obj, **kw) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, **kw) + "\n"


def _build_request(page, reader: str, models) -> Request:
    if isinstance(page, TableInput):
        block = paper_block(page.context)
        lead = (block,) if block is not None else ()
        if reader == "a":
            if page.png_data:
                parts = [(d, *z) for d, z in zip(page.png_data, page.png_sizes)]
            else:
                parts = [(p.read_bytes(), *png_size(p)) for p in page.pngs]
            content = lead + user_content_images(parts)
            return Request(models.reader_image, SYSTEM_IMAGE, content,
                           REPLY_SCHEMA, models.max_tokens, models.effort, models.thinking)
        return Request(models.reader_text, SYSTEM_TEXT, lead + user_content_texts(page.texts),
                       REPLY_SCHEMA, models.max_tokens, models.effort, models.thinking)
    if reader == "a":
        png = page.png.read_bytes()
        return Request(models.reader_image, SYSTEM_IMAGE, user_content_image(png, *png_size(page.png)),
                       REPLY_SCHEMA, models.max_tokens, models.effort, models.thinking)
    return Request(models.reader_text, SYSTEM_TEXT, user_content_text(page_text(page.pdf)),
                   REPLY_SCHEMA, models.max_tokens, models.effort, models.thinking)


def _bound_and_worst(req: Request, batch: bool = False) -> tuple[int, int]:
    texts = [b.text for b in req.content if not isinstance(b, ImageBlock)]
    texts.append(json.dumps(REPLY_SCHEMA))
    images = [(b.width, b.height) for b in req.content if isinstance(b, ImageBlock)]
    bound = prompt_bound(req.system, texts, images)
    return bound, worst_case_nano(req.model, bound, req.max_tokens, batch)


def _error_text(e: Exception) -> str:
    status = getattr(e, "status_code", None)
    tail = f" (HTTP {status})" if isinstance(status, int) and not isinstance(status, bool) else ""
    return type(e).__name__ + tail


_SHORT_MIN_TEXT = 30      # a text with fewer numbers is never held to the count
_SHORT_FACTOR = 3         # a reply must list at least a third of the numbers the text holds
_NUMBER = re.compile(r"[0-9]+(?:[.,][0-9]+)*")
_DIGIT = re.compile(r"[0-9]")


def _text_numbers(page: TableInput) -> int:
    return len(_NUMBER.findall(" ".join(page.texts)))


def _validate(stop_reason, text, page):
    """(table, None, sources) when the reply passes as it stands, else (None, a fixed category, ()).

    No text of the reply ever enters a reason."""
    if stop_reason != "end_turn":
        return None, f"not end_turn: {stop_reason}", ()
    if text is None:
        return None, "no text", ()
    try:
        if isinstance(page, TableInput):
            table, sources = parse_reply_full(text, page.paper_id, page.table_id)
            m = sum(1 for c in table.cells if _DIGIT.search(c.raw))
            t = _text_numbers(page)
            if t >= _SHORT_MIN_TEXT and _SHORT_FACTOR * m < t:
                return None, f"lists {m} numbers; the table's text holds about {t}", ()
            return table, None, sources
        return parse_reply(text, page.paper_id, page.table_id), None, ()
    except InvalidReply as e:
        if str(e).startswith("not valid JSON"):
            return None, "not valid JSON", ()
        return None, "does not fit the reply format", ()
    except Exception:
        return None, "does not fit the reply format", ()


def _write_sources(out_dir: Path, page, reader: str, sources) -> None:
    """The words that state each note, beside the table file and before it (cut tables only)."""
    if isinstance(page, TableInput):
        _write_atomic(out_dir / f"{page.pair_id}.{reader}.sources.json",
                      _json_text([{"field": x.field, "where": x.where, "words": x.words} for x in sources]))


def _counted(rows, table_id: str, reader: str) -> list[dict]:
    """A reader's attempts: its ledger rows with outcome ok, invalid or bound_exceeded, and the
    batch entries that failed (error:batch-<kind>, which cost nothing but use up an attempt)."""
    return [r for r in rows
            if r["purpose"] == "transcribe" and r["pair_id"] == table_id and r["reader"] == reader
            and (r["outcome"] in ("ok", "invalid", "bound_exceeded") or r["outcome"].startswith(_BATCH_FAIL))]


def _done(out_dir: Path, table_id: str, reader: str) -> bool:
    return ((out_dir / f"{table_id}.{reader}.json").exists()
            or (out_dir / f"{table_id}.{reader}.unreadable.json").exists())


def transcribe(synth_dir, out_dir, client, models, budget: Budget, dry_run: bool = False,
               batch: bool = False) -> TranscribeSummary:
    return _transcribe_inputs(list_pages(Path(synth_dir)), out_dir, client, models, budget, dry_run, batch)


def transcribe_tables(tables_dir, out_dir, client, models, budget: Budget, dry_run: bool = False,
                      items=None, allowed_papers=None, batch: bool = False) -> TranscribeSummary:
    """The same run over the cut tables the router forwarded.

    With `items` it reads exactly those tables and lists nothing again; with `allowed_papers` it
    refuses, before any call, a table whose paper is not in the set."""
    items = list(list_cut_tables(Path(tables_dir)) if items is None else items)
    if allowed_papers is not None:
        outside = sorted({i.paper_id for i in items} - set(allowed_papers))
        if outside:
            raise ValueError("a table's paper is not on the calibration list: " + ", ".join(outside))
    return _transcribe_inputs(items, out_dir, client, models, budget, dry_run, batch)


def _transcribe_inputs(pages, out_dir, client, models, budget: Budget, dry_run: bool,
                       batch: bool = False) -> TranscribeSummary:
    out_dir = Path(out_dir)
    s = TranscribeSummary(tables=len(pages))
    if dry_run:
        rows = CallLedger.read_rows(out_dir / "calls.sqlite") or []   # read-only; never creates a file
        s.spent_nano = sum(r["cost_nano"] for r in rows)
        sent = _sent_items(out_dir, rows, batch)
        s.uncollected_batches = sent["batches"]
        for page in pages:
            for reader in "ab":
                if _done(out_dir, page.pair_id, reader):
                    s.skipped_existing += 1
                    continue
                n_sent = sent["items"].get((page.pair_id, reader), 0)
                left = max(0, _ATTEMPTS - len(_counted(rows, page.pair_id, reader)) - n_sent)
                s.planned_calls += 1
                worst = _bound_and_worst(_build_request(page, reader, models), batch)[1]
                s.worst_case_nano += (left + n_sent) * worst    # an item already sent counts as one of the attempts
        return s
    out_dir.mkdir(parents=True, exist_ok=True)
    lock = _take_lock(out_dir)
    try:
        if not batch and _uncollected(out_dir):
            raise BatchNotCollected("a batch was sent and not collected: run transcribe with --batch to collect it first")
        (_run_batch if batch else _run)(pages, out_dir, client, models, budget, s)
    finally:
        lock.close()
    return s


def _run(pages, out_dir: Path, client, models, budget: Budget, s: TranscribeSummary) -> None:
    (out_dir / "raw").mkdir(exist_ok=True)
    ledger = CallLedger(out_dir / "calls.sqlite")
    try:
        for page in pages:
            worked = False
            gate = {"checked": False}   # the pause is checked once per table, before its first call
            for reader in "ab":
                if _done(out_dir, page.pair_id, reader):
                    s.skipped_existing += 1
                    continue
                worked = True
                if not _read(page, reader, out_dir, client, models, budget, ledger, s, gate):
                    return
            if worked and budget.paused(ledger.spent_nano()):
                s.stopped = "pause"
                return
    finally:
        s.spent_nano = ledger.spent_nano()


def _write_table(out_dir: Path, page, reader: str, table, sources, s: TranscribeSummary) -> None:
    _write_sources(out_dir, page, reader, sources)
    _write_atomic(out_dir / f"{page.pair_id}.{reader}.json", _json_text(table_to_dict(table)))
    s.written[reader] += 1


def _write_unreadable(out_dir: Path, page, reader: str, reasons, s: TranscribeSummary) -> None:
    _write_atomic(out_dir / f"{page.pair_id}.{reader}.unreadable.json",
                  _json_text({"reader": reader, "attempts": _ATTEMPTS, "reasons": reasons}))
    s.unreadable[reader] += 1


def _replay(page, reader, req, digest, out_dir: Path, ledger, s):
    """What the ledger and the kept replies already say about one reader of one page.

    Returns (state, counted, reasons): state "stop" (s.stopped is set), "done" (a kept reply was
    valid and its table is now written) or "open" (the attempts so far, with why each failed)."""
    counted = _counted(ledger.rows(), page.pair_id, reader)
    for r in counted:
        if r["model"] != req.model:
            s.stopped, s.error = "error", "reader model changed"
            return "stop", counted, []
        if r["request_sha256"] != digest:
            s.stopped, s.error = "error", "reader request changed"
            return "stop", counted, []
    if any(r["outcome"] == "bound_exceeded" for r in counted):
        s.stopped, s.error = "error", "prompt bound exceeded"
        return "stop", counted, []
    reasons: list[str] = []
    for r in counted:
        if r["outcome"].startswith(_BATCH_FAIL):
            reasons.append("batch " + r["outcome"][len(_BATCH_FAIL):])
            continue
        raw_path = out_dir / "raw" / f"{page.pair_id}.{reader}.{r['attempt']}.json"
        if not raw_path.exists():
            reasons.append("reply not kept")
            continue
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
        if raw["model"] != req.model:
            s.stopped, s.error = "error", "reader model changed"
            return "stop", counted, []
        table, reason, sources = _validate(raw["stop_reason"], raw["text"], page)
        if table is not None:
            _write_table(out_dir, page, reader, table, sources, s)
            return "done", counted, []
        reasons.append(reason)
    return "open", counted, reasons


def _read(page, reader, out_dir: Path, client, models, budget, ledger, s, gate) -> bool:
    """One reader's work on one page. False when the run must end (s.stopped is set).

    The ledger is the record of what was paid for: a reader's attempts are its ledger rows with
    outcome ok, invalid or bound_exceeded, never more than two across all runs. Every paid call is
    a ledger row, even one cut short by an interrupt.
    """
    req = _build_request(page, reader, models)
    bound, worst = _bound_and_worst(req)
    digest = request_sha256(req)
    state, counted, reasons = _replay(page, reader, req, digest, out_dir, ledger, s)
    if state != "open":
        return state == "done"
    for attempt in range(len(counted) + 1, _ATTEMPTS + 1):
        if not gate["checked"]:
            gate["checked"] = True
            if budget.paused(ledger.spent_nano()):
                s.stopped = "pause"
                return False
        try:
            budget.check_before(ledger.spent_nano(), worst)
        except BudgetStop:
            s.stopped = "budget"
            return False
        s.calls += 1
        try:
            reply = client.send(req)
        except Exception as e:
            ledger.record(CallRecord("transcribe", req.model, page.pair_id, reader, attempt, _ZERO,
                                     worst, True, f"error:{type(e).__name__}", digest))
            s.stopped, s.error = "error", _error_text(e)
            return False
        except BaseException as e:   # an interrupt: the call may have been paid for
            ledger.record(CallRecord("transcribe", req.model, page.pair_id, reader, attempt, _ZERO,
                                     worst, True, f"error:{type(e).__name__}", digest))
            raise
        exceeded = reply.usage.prompt_tokens > bound
        table, reason, sources = _validate(reply.stop_reason, reply.text, page)
        outcome = "bound_exceeded" if exceeded else ("ok" if table is not None else "invalid")
        ledger.record(CallRecord("transcribe", req.model, page.pair_id, reader, attempt, reply.usage,
                                 cost_nano(req.model, reply.usage), False, outcome, digest))
        _write_atomic(out_dir / "raw" / f"{page.pair_id}.{reader}.{attempt}.json",
                      _json_text({"model": req.model, "stop_reason": reply.stop_reason, "text": reply.text}))
        if exceeded:
            s.stopped, s.error = "error", "prompt bound exceeded"
            return False
        if table is not None:
            _write_table(out_dir, page, reader, table, sources, s)
            return True
        reasons.append(reason)
    _write_unreadable(out_dir, page, reader, reasons, s)
    return True


# ---- batched reading: the same requests and checks through the Message Batches API ----

_STATE = "batches.json"


def _load_state(path: Path) -> dict:
    if not path.exists():
        return {"batches": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _save_state(path: Path, state: dict) -> None:
    _write_atomic(path, _json_text(state))


def _settle(entry: dict, by_id: dict, models, ledger, out_dir: Path, client, s: TranscribeSummary) -> None:
    """Collect one submitted batch and record every entry in the ledger, once.

    An entry that already has a ledger row (a run stopped after recording some) is skipped."""
    try:
        results = client.collect(entry["id"])
    except Exception as e:           # the entry stays uncollected: a later run collects it
        s.stopped, s.error = "error", _error_text(e)
        return
    have = {(r["pair_id"], r["reader"], r["attempt"]) for r in ledger.rows() if r["purpose"] == "transcribe"}
    for cid, m in entry["items"].items():
        pair, reader, attempt, digest = m["pair_id"], m["reader"], m["attempt"], m["request_sha256"]
        model = models.reader_image if reader == "a" else models.reader_text
        res = results.get(cid, "missing")
        raw_path = out_dir / "raw" / f"{pair}.{reader}.{attempt}.json"
        if (pair, reader, attempt) in have:
            if not isinstance(res, str) and not raw_path.exists():    # row kept, reply file lost
                _write_atomic(raw_path, _json_text({"model": model, "stop_reason": res.stop_reason, "text": res.text}))
            continue
        if isinstance(res, str):   # errored, expired, canceled: nothing was charged
            ledger.record(CallRecord("transcribe", model, pair, reader, attempt, _ZERO, 0, False,
                                     _BATCH_FAIL + res, digest, True))
            continue
        page = by_id.get(pair)
        bound = m.get("bound")      # kept in batches.json, so a pair no longer in this run is held to it too
        if bound is None and page is not None:
            bound = _bound_and_worst(_build_request(page, reader, models))[0]
        exceeded = bound is not None and res.usage.prompt_tokens > bound
        table = _validate(res.stop_reason, res.text, page)[0] if page is not None else None
        outcome = "bound_exceeded" if exceeded else ("ok" if table is not None else "invalid")
        _write_atomic(raw_path, _json_text({"model": model, "stop_reason": res.stop_reason, "text": res.text}))
        ledger.record(CallRecord("transcribe", model, pair, reader, attempt, res.usage,
                                 cost_nano(model, res.usage, batch=True), False, outcome, digest, True))
        if exceeded:
            s.stopped, s.error = "error", "prompt bound exceeded"
    entry["collected"] = True


def _uncollected(out_dir: Path) -> list[dict]:
    """The entries of batches.json that were sent (or may have been) and not yet collected."""
    path = Path(out_dir) / _STATE
    if not path.exists():
        return []
    return [e for e in _load_state(path)["batches"] if not e["collected"]]


def _sent_items(out_dir: Path, rows, batch: bool) -> dict:
    """For a dry run: how many batches wait to be collected, and the items in them (per table and reader) that
    have no ledger row yet. Reads only; nothing is created."""
    out = {"batches": 0, "items": {}}
    entries = _uncollected(out_dir)
    out["batches"] = len(entries)
    if not batch:
        return out
    have = {(r["pair_id"], r["reader"], r["attempt"]) for r in rows if r["purpose"] == "transcribe"}
    for e in entries:
        for m in e["items"].values():
            if (m["pair_id"], m["reader"], m["attempt"]) not in have:
                key = (m["pair_id"], m["reader"])
                out["items"][key] = out["items"].get(key, 0) + 1
    return out


def _run_batch(pages, out_dir: Path, client, models, budget: Budget, s: TranscribeSummary) -> None:
    """Rounds of one batch each: every reader still needing a call, then only those whose reply failed."""
    (out_dir / "raw").mkdir(exist_ok=True)
    ledger = CallLedger(out_dir / "calls.sqlite")
    state_path = out_dir / _STATE
    by_id = {p.pair_id: p for p in pages}
    try:
        state = _load_state(state_path)
        for entry in state["batches"]:       # a batch from an earlier run is collected, never sent again
            if entry["collected"]:
                continue
            if entry["id"] is None:
                s.stopped, s.error = "error", ("a batch may have been sent without its id being saved; "
                                               "check the Anthropic console, then edit batches.json")
                return
            s.batch_ids.append(entry["id"])
            _settle(entry, by_id, models, ledger, out_dir, client, s)
            _save_state(state_path, state)
            if s.stopped:
                return
        count_skips = True

        def plan():
            """Write what the ledger already settles. The readers that still need a call, or None on a stop."""
            nonlocal count_skips
            pending = []
            for page in pages:
                for reader in "ab":
                    if _done(out_dir, page.pair_id, reader):
                        s.skipped_existing += count_skips
                        continue
                    req = _build_request(page, reader, models)
                    bound, worst = _bound_and_worst(req, True)
                    digest = request_sha256(req)
                    st, counted, reasons = _replay(page, reader, req, digest, out_dir, ledger, s)
                    if st == "stop":
                        return None
                    if st == "done":
                        continue
                    if len(counted) >= _ATTEMPTS:
                        _write_unreadable(out_dir, page, reader, reasons, s)
                        continue
                    pending.append((page, reader, len(counted) + 1, req, digest, worst, bound))
            count_skips = False
            return pending

        while True:
            pending = plan()
            if not pending:
                return
            if budget.paused(ledger.spent_nano()):
                s.stopped = "pause"
                return
            take, total, cut = [], 0, None
            for item in pending:
                try:
                    budget.check_before(ledger.spent_nano() + total, item[5])
                except BudgetStop:
                    cut = "budget"
                    break
                if budget.over_pause_line(ledger.spent_nano() + total + item[5]):
                    cut = "pause"                # a round stays under the 80% line unless the owner went past it
                    break
                total += item[5]
                take.append(item)
            if not take:
                s.stopped = cut
                return
            items, mapping = [], {}
            for n, (page, reader, attempt, req, digest, _, bound) in enumerate(take):
                cid = f"c{n:05d}"
                items.append((cid, req))
                mapping[cid] = {"pair_id": page.pair_id, "reader": reader, "attempt": attempt,
                                "request_sha256": digest, "bound": bound}
            entry = {"id": None, "collected": False, "items": mapping}
            state["batches"].append(entry)
            _save_state(state_path, state)       # before sending, so a stop can never lead to sending twice
            try:
                entry["id"] = client.submit(items)
            except Exception as e:
                if is_rejection(e):              # the API refused it outright: nothing was created
                    state["batches"].remove(entry)
                    _save_state(state_path, state)
                # any other failure (timeout, connection, 5xx): a batch may exist whose reply was lost, so
                # the entry stays with no id and the next run will not send again
                s.stopped, s.error = "error", _error_text(e)
                return
            _save_state(state_path, state)
            s.batch_ids.append(entry["id"])
            s.calls += len(take)
            _settle(entry, by_id, models, ledger, out_dir, client, s)
            _save_state(state_path, state)
            if s.stopped:
                return
            if len(take) < len(pending):
                plan()                           # the replies just collected are turned into files
                s.stopped = s.stopped or cut
                return
    finally:
        s.spent_nano = ledger.spent_nano()
