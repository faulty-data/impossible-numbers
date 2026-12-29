"""The reader models, pinned in the protocol file under [models]."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .prices import PRICES

_KEYS = ("reader_image", "reader_text", "reader_effort", "reader_thinking", "reader_max_tokens")
_ROUTER_KEYS = ("router", "router_effort", "router_thinking", "router_max_tokens")
_VERIFY_KEYS = ("reread", "reread_effort", "reread_thinking", "reread_max_tokens", "innocent_first",
                "innocent_second", "innocent_effort", "innocent_thinking", "innocent_max_tokens", "paper_max_chars")
_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_THINKING = ("adaptive", "disabled", "between_tools")
_SONNET = "claude-sonnet-5-5"
_NO_DISABLE = (_SONNET, "claude-opus-5-5", "claude-fable-5-2")


@dataclass(frozen=True)
class ReaderModels:
    reader_image: str
    reader_text: str
    effort: str
    thinking: str
    max_tokens: int


def load_models(protocol_path) -> ReaderModels:
    with open(Path(protocol_path), "rb") as f:
        table = tomllib.load(f).get("models")
    if not isinstance(table, dict):
        raise ValueError("models: the [models] table is missing")
    for k in _KEYS:
        if k not in table:
            raise ValueError(f"{k}: missing from [models]")
    for k in table:
        if k not in _KEYS and k not in _ROUTER_KEYS and k not in _VERIFY_KEYS:
            raise ValueError(f"{k}: unknown key in [models]")
    for k in ("reader_image", "reader_text"):
        if not isinstance(table[k], str) or table[k] not in PRICES:
            raise ValueError(f"{k}: not a model with a known price")
    if table["reader_effort"] not in _EFFORTS:
        raise ValueError("reader_effort: not one of " + ", ".join(_EFFORTS))
    if table["reader_thinking"] not in _THINKING:
        raise ValueError("reader_thinking: not one of " + ", ".join(_THINKING))
    thinking, effort = table["reader_thinking"], table["reader_effort"]
    if thinking in ("disabled", "between_tools") and effort in ("xhigh", "max"):
        raise ValueError(f"reader_thinking: {thinking} is accepted only at effort high or below")
    if thinking == "between_tools" and not (table["reader_image"] == _SONNET and table["reader_text"] == _SONNET):
        raise ValueError(f"reader_thinking: between_tools is accepted only by {_SONNET}")
    if thinking == "disabled":
        for k in ("reader_image", "reader_text"):
            if table[k] in _NO_DISABLE:
                raise ValueError(f"reader_thinking: disabled is not accepted by {table[k]}")
    mt = table["reader_max_tokens"]
    if type(mt) is not int or not 1 <= mt <= 64000:
        raise ValueError("reader_max_tokens: not an integer from 1 to 64000")
    return ReaderModels(table["reader_image"], table["reader_text"], table["reader_effort"],
                        table["reader_thinking"], mt)


@dataclass(frozen=True)
class RouterModel:
    model: str
    effort: str
    thinking: str
    max_tokens: int


def load_router(protocol_path) -> RouterModel:
    load_models(protocol_path)
    with open(Path(protocol_path), "rb") as f:
        table = tomllib.load(f)["models"]
    for k in _ROUTER_KEYS:
        if k not in table:
            raise ValueError(f"{k}: missing from [models]")
    model, effort, thinking = table["router"], table["router_effort"], table["router_thinking"]
    if not isinstance(model, str) or model not in PRICES:
        raise ValueError("router: not a model with a known price")
    if effort not in _EFFORTS:
        raise ValueError("router_effort: not one of " + ", ".join(_EFFORTS))
    if thinking not in _THINKING:
        raise ValueError("router_thinking: not one of " + ", ".join(_THINKING))
    if thinking in ("disabled", "between_tools") and effort in ("xhigh", "max"):
        raise ValueError(f"router_thinking: {thinking} is accepted only at effort high or below")
    if thinking == "between_tools" and model != _SONNET:
        raise ValueError(f"router_thinking: between_tools is accepted only by {_SONNET}")
    if thinking == "disabled" and model in _NO_DISABLE:
        raise ValueError(f"router_thinking: disabled is not accepted by {model}")
    mt = table["router_max_tokens"]
    if type(mt) is not int or not 1 <= mt <= 4000:
        raise ValueError("router_max_tokens: not an integer from 1 to 4000")
    return RouterModel(model, effort, thinking, mt)


@dataclass(frozen=True)
class VerifyModels:
    reread: str
    reread_effort: str
    reread_thinking: str
    reread_max_tokens: int
    innocent_first: str
    innocent_second: str
    innocent_effort: str
    innocent_thinking: str
    innocent_max_tokens: int
    paper_max_chars: int


def _check_setting(table, prefix, models) -> None:
    effort, thinking = table[prefix + "_effort"], table[prefix + "_thinking"]
    if effort not in _EFFORTS:
        raise ValueError(f"{prefix}_effort: not one of " + ", ".join(_EFFORTS))
    if thinking not in _THINKING:
        raise ValueError(f"{prefix}_thinking: not one of " + ", ".join(_THINKING))
    if thinking in ("disabled", "between_tools") and effort in ("xhigh", "max"):
        raise ValueError(f"{prefix}_thinking: {thinking} is accepted only at effort high or below")
    if thinking == "between_tools" and any(m != _SONNET for m in models):
        raise ValueError(f"{prefix}_thinking: between_tools is accepted only by {_SONNET}")
    if thinking == "disabled":
        for m in models:
            if m in _NO_DISABLE:
                raise ValueError(f"{prefix}_thinking: disabled is not accepted by {m}")
    mt = table[prefix + "_max_tokens"]
    if type(mt) is not int or not 1 <= mt <= 64000:
        raise ValueError(f"{prefix}_max_tokens: not an integer from 1 to 64000")


def load_verify_models(protocol_path) -> VerifyModels:
    load_models(protocol_path)
    with open(Path(protocol_path), "rb") as f:
        table = tomllib.load(f)["models"]
    for k in _VERIFY_KEYS:
        if k not in table:
            raise ValueError(f"{k}: missing from [models]")
    for k in ("reread", "innocent_first", "innocent_second"):
        if not isinstance(table[k], str) or table[k] not in PRICES:
            raise ValueError(f"{k}: not a model with a known price")
    _check_setting(table, "reread", (table["reread"],))
    _check_setting(table, "innocent", (table["innocent_first"], table["innocent_second"]))
    n = table["paper_max_chars"]
    if type(n) is not int or n < 1:
        raise ValueError("paper_max_chars: not a positive integer")
    return VerifyModels(*(table[k] for k in _VERIFY_KEYS))
