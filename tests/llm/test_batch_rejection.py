"""Only a definite refusal lets a failed submit drop its batch entry."""
import pytest

anthropic = pytest.importorskip("anthropic")
httpx = pytest.importorskip("httpx2")

from table_check.llm.client import is_rejection


def _err(code):
    req = httpx.Request("POST", "http://x.invalid")
    return anthropic.APIStatusError("x", response=httpx.Response(code, request=req), body=None)


def test_definite_refusals():
    for code in (400, 401, 403, 404, 413, 422):
        assert is_rejection(_err(code))


def test_ambiguous_codes_are_not_refusals():
    for code in (408, 409, 429, 500, 529):
        assert not is_rejection(_err(code))
    assert not is_rejection(TimeoutError())
