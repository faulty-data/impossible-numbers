"""The model client: request and reply types, a scripted fake for tests, and the real client.

The SDK is imported only inside AnthropicClient.__init__. The key is never read here: the SDK
finds it in the environment by itself.
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass
from typing import Protocol

from .prices import Usage


@dataclass(frozen=True)
class ImageBlock:
    png: bytes
    width: int
    height: int


@dataclass(frozen=True)
class TextBlock:
    text: str
    cache: bool = False


@dataclass(frozen=True)
class Request:
    model: str
    system: str
    content: tuple[ImageBlock | TextBlock, ...]
    schema: dict
    max_tokens: int
    effort: str
    thinking: str


@dataclass(frozen=True)
class Reply:
    text: str | None
    stop_reason: str
    usage: Usage
    model: str


class ModelClient(Protocol):
    def send(self, req: Request) -> Reply: ...


class BatchClient(Protocol):
    def submit(self, items: list[tuple[str, Request]]) -> str: ...
    def collect(self, batch_id: str) -> dict[str, "Reply | str"]: ...


def request_sha256(req: Request) -> str:
    content = []
    for b in req.content:
        if isinstance(b, ImageBlock):
            content.append({"png_sha256": hashlib.sha256(b.png).hexdigest(),
                            "width": b.width, "height": b.height})
        else:
            content.append({"text": b.text, "cache": True} if b.cache else {"text": b.text})
    obj = {"model": req.model, "system": req.system, "content": content, "schema": req.schema,
           "max_tokens": req.max_tokens, "effort": req.effort, "thinking": req.thinking}
    text = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class FakeClient:
    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.sent: list[Request] = []

    def send(self, req: Request) -> Reply:
        self.sent.append(req)
        if not self.script:
            raise IndexError("fake client has no reply left")
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeBatchClient:
    """A scripted stand-in for the batch client.

    `script` is a list with one entry per submit: the results for that batch's items in order
    (a Reply, or an error kind such as "errored"). `known` maps a batch id from an earlier run to
    its results by custom_id. `collect_error` is raised by collect, as an interrupt would be."""

    def __init__(self, script: list, known: dict | None = None, collect_error: BaseException | None = None,
                 submit_error: BaseException | None = None) -> None:
        self.script = [list(x) for x in script]
        self.known = dict(known or {})
        self.collect_error = collect_error
        self.submit_error = submit_error
        self.submitted: list[list[tuple[str, Request]]] = []
        self.collected: list[str] = []
        self._by_id: dict[str, dict] = {}

    def submit(self, items: list[tuple[str, Request]]) -> str:
        if self.submit_error is not None:
            raise self.submit_error
        if not self.script:
            raise IndexError("fake batch client has no results left")
        results = self.script.pop(0)
        if len(results) != len(items):
            raise ValueError(f"fake batch holds {len(results)} results for {len(items)} items")
        self.submitted.append(list(items))
        batch_id = f"fake-batch-{len(self.submitted)}"
        self._by_id[batch_id] = {cid: r for (cid, _), r in zip(items, results)}
        return batch_id

    def collect(self, batch_id: str) -> dict:
        if self.collect_error is not None:
            raise self.collect_error
        self.collected.append(batch_id)
        return dict(self._by_id[batch_id] if batch_id in self._by_id else self.known[batch_id])


def build_params(req: Request) -> dict:
    blocks = []
    for b in req.content:
        if isinstance(b, ImageBlock):
            blocks.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/png",
                "data": base64.standard_b64encode(b.png).decode("ascii")}})
        else:
            block = {"type": "text", "text": b.text}
            if b.cache:
                block["cache_control"] = {"type": "ephemeral"}
            blocks.append(block)
    return {
        "model": req.model,
        "max_tokens": req.max_tokens,
        "system": [{"type": "text", "text": req.system, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": blocks}],
        "output_config": {"effort": req.effort,
                          "format": {"type": "json_schema", "schema": req.schema}},
        "thinking": {"type": req.thinking},
    }


def _reply_from_message(response) -> Reply:
    text = None
    for block in response.content:
        if block.type == "text":
            text = block.text
            break
    u = response.usage
    usage = Usage(u.input_tokens, u.output_tokens,
                  u.cache_creation_input_tokens or 0, u.cache_read_input_tokens or 0)
    return Reply(text=text, stop_reason=response.stop_reason, usage=usage, model=response.model)


class AnthropicClient:
    def __init__(self) -> None:
        import anthropic
        self._client = anthropic.Anthropic(max_retries=0, timeout=180.0)

    def send(self, req: Request) -> Reply:
        with self._client.messages.stream(**build_params(req)) as stream:
            response = stream.get_final_message()
        return _reply_from_message(response)

    def ping(self, model: str, thinking: str) -> None:
        self._client.messages.create(
            model=model, max_tokens=16,
            messages=[{"role": "user", "content": "Reply with the word ready."}],
            thinking={"type": thinking}, output_config={"effort": "low"})


_MAX_TRIES = 10
_MAX_WAIT = 300


def _status(e: Exception):
    s = getattr(e, "status_code", None)
    return s if isinstance(s, int) and not isinstance(s, bool) else None


def is_transient(e: Exception) -> bool:
    """A connection error, a timeout, a 5xx or a 429: worth trying again."""
    import anthropic
    if isinstance(e, anthropic.APIConnectionError):     # includes APITimeoutError
        return True
    s = _status(e)
    return isinstance(e, anthropic.APIStatusError) and s is not None and (s >= 500 or s == 429)


def is_rejection(e: Exception) -> bool:
    """A definite refusal by the API: no batch was created. 408, 409 and 429 are not definite."""
    import anthropic
    s = _status(e)
    return isinstance(e, anthropic.APIStatusError) and s in (400, 401, 403, 404, 413, 422)


class AnthropicBatchClient:
    """Message Batches API: the same request body as AnthropicClient, at half price, within 24 hours."""

    def __init__(self, poll_seconds: int = 60, sleep=time.sleep, say=print) -> None:
        import anthropic
        self._client = anthropic.Anthropic(max_retries=0, timeout=180.0)
        self._poll = poll_seconds
        self._sleep = sleep
        self._say = say

    def submit(self, items: list[tuple[str, Request]]) -> str:
        batch = self._client.messages.batches.create(
            requests=[{"custom_id": cid, "params": build_params(req)} for cid, req in items])
        return batch.id

    def _retrying(self, call):
        """Run call(); a transient error (connection, timeout, 5xx, 429) is waited out and tried again,
        up to 10 tries in a row, each wait doubling from 5 seconds to at most 5 minutes. Any other
        error, a 4xx among them, is raised at once."""
        failures = 0
        while True:
            try:
                return call()
            except Exception as e:
                failures += 1
                if not is_transient(e) or failures >= _MAX_TRIES:
                    raise
                self._say(f"transient error ({type(e).__name__}); trying again")
                self._sleep(min(_MAX_WAIT, 5 * 2 ** (failures - 1)))

    def collect(self, batch_id: str) -> dict:
        while True:
            batch = self._retrying(lambda: self._client.messages.batches.retrieve(batch_id))
            c = batch.request_counts
            self._say(f"batch {batch_id}: {batch.processing_status}; processing {c.processing}, "
                      f"succeeded {c.succeeded}, errored {c.errored}, canceled {c.canceled}, expired {c.expired}")
            if batch.processing_status == "ended":
                break
            self._sleep(self._poll)
        out: dict = {}
        def fetch():
            got = {}
            for entry in self._client.messages.batches.results(batch_id):
                r = entry.result
                got[entry.custom_id] = _reply_from_message(r.message) if r.type == "succeeded" else r.type
            return got
        return self._retrying(fetch)


def make_client() -> AnthropicClient:
    return AnthropicClient()


def make_batch_client(poll_seconds: int = 60) -> AnthropicBatchClient:
    return AnthropicBatchClient(poll_seconds)
