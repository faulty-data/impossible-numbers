# tests/llm/test_client.py
import base64, os, subprocess, sys
from dataclasses import replace
import pytest
from table_check.llm.client import (FakeClient, ImageBlock, Reply, Request, TextBlock, build_params,
                                    request_sha256)
from table_check.llm.models import ReaderModels, load_models
from table_check.llm.prices import Usage
PNG = b"\x89PNG\r\n\x1a\nfake"
REQ = Request(model="claude-haiku-5-5", system="S", content=(ImageBlock(PNG, 1240, 1754), TextBlock("page")),
              schema={"type": "object"}, max_tokens=100, effort="low", thinking="disabled")
def test_fake_client_replays_and_records():
    reply = Reply(text='{"x": 1}', stop_reason="end_turn", usage=Usage(10, 5, 0, 0), model="claude-haiku-5-5")
    fc = FakeClient([reply, RuntimeError("boom")])
    assert fc.send(REQ) == reply and fc.sent == [REQ]
    with pytest.raises(RuntimeError):
        fc.send(REQ)
    with pytest.raises(IndexError):
        fc.send(REQ)
    assert len(fc.sent) == 3
def test_request_hash():
    h = request_sha256(REQ)
    assert len(h) == 64 and h == request_sha256(replace(REQ)) and h != request_sha256(replace(REQ, system="T"))
    assert h != request_sha256(replace(REQ, content=(ImageBlock(PNG + b"x", 1240, 1754), TextBlock("page"))))
def test_build_params():
    p = build_params(REQ)
    assert set(p) == {"model", "max_tokens", "system", "messages", "output_config", "thinking"}
    assert p["model"] == "claude-haiku-5-5" and p["max_tokens"] == 100
    assert p["system"] == [{"type": "text", "text": "S", "cache_control": {"type": "ephemeral"}}]
    assert p["messages"] == [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                     "data": base64.standard_b64encode(PNG).decode("ascii")}},
        {"type": "text", "text": "page"}]}]
    assert p["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": {"type": "object"}}}
    assert p["thinking"] == {"type": "disabled"}
def test_sdk_not_imported_by_the_module():
    code = "import sys, table_check.llm.client, table_check.llm.models; print('anthropic' in sys.modules)"
    env = dict(os.environ, PYTHONPATH="src")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", env=env, check=True)
    assert out.stdout.strip() == "False"
def test_models_from_the_protocol():
    assert load_models("protocol/protocol.toml") == ReaderModels(
        "claude-sonnet-5-5", "claude-sonnet-5-5", "medium", "between_tools", 32000)
GOOD = ('reader_image = "claude-haiku-5-5"\nreader_text = "claude-haiku-5-5"\nreader_effort = "low"\n'
        'reader_thinking = "disabled"\nreader_max_tokens = 8000\n')
SONNET = ('reader_image = "claude-sonnet-5-5"\nreader_text = "claude-sonnet-5-5"\nreader_effort = "low"\n'
          'reader_thinking = "between_tools"\nreader_max_tokens = 8000\n')


def _write(tmp_path, body):
    p = tmp_path / "p.toml"
    p.write_text("[models]\n" + body, encoding="utf-8")
    return p


def test_sonnet_with_between_tools_loads(tmp_path):
    assert load_models(_write(tmp_path, SONNET)).thinking == "between_tools"
    assert load_models(_write(tmp_path, SONNET.replace('"low"', '"high"'))).effort == "high"


@pytest.mark.parametrize("body", [
    GOOD.replace('"disabled"', '"between_tools"'),
    SONNET.replace('reader_text = "claude-sonnet-5-5"', 'reader_text = "claude-haiku-5-5"'),
    SONNET.replace('"low"', '"xhigh"'),
    SONNET.replace('"low"', '"max"'),
    SONNET.replace("between_tools", "disabled"),
    SONNET.replace("claude-sonnet-5-5", "claude-opus-5-5").replace("between_tools", "disabled"),
    SONNET.replace("claude-sonnet-5-5", "claude-fable-5-2").replace("between_tools", "disabled"),
    GOOD.replace('reader_text = "claude-haiku-5-5"', 'reader_text = "claude-sonnet-5-5"'),
    GOOD.replace('"low"', '"max"'),
])
def test_thinking_refusals(tmp_path, body):
    with pytest.raises(ValueError, match="reader_thinking") as e:
        load_models(_write(tmp_path, body))
    assert len(str(e.value).splitlines()) == 1


def test_disabled_message_names_the_model(tmp_path):
    with pytest.raises(ValueError, match="disabled is not accepted by claude-sonnet-5-5"):
        load_models(_write(tmp_path, SONNET.replace("between_tools", "disabled")))


def test_build_params_sends_between_tools():
    assert build_params(replace(REQ, thinking="between_tools"))["thinking"] == {"type": "between_tools"}


def test_ping_sends_the_given_thinking(monkeypatch):
    import types
    from table_check.llm.client import AnthropicClient
    calls = []
    fake_sdk = types.ModuleType("anthropic")
    fake_sdk.Anthropic = lambda **kw: types.SimpleNamespace(
        messages=types.SimpleNamespace(create=lambda **k: calls.append(k)))
    monkeypatch.setitem(sys.modules, "anthropic", fake_sdk)
    AnthropicClient().ping("claude-sonnet-5-5", "between_tools")
    assert calls[0]["thinking"] == {"type": "between_tools"}
    assert calls[0]["max_tokens"] == 16 and calls[0]["output_config"] == {"effort": "low"}
    assert calls[0]["model"] == "claude-sonnet-5-5"
@pytest.mark.parametrize("change", [
    ('reader_effort = "low"', 'reader_effort = "max"'),
    ('reader_image = "claude-haiku-5-5"', 'reader_image = "claude-haiku-4-5"'),
    ('reader_thinking = "disabled"', 'reader_thinking = "enabled"'),
    ("reader_max_tokens = 8000", "reader_max_tokens = 0"),
    ("reader_max_tokens = 8000", "reader_max_tokens = true"),
    ("reader_max_tokens = 8000", "reader_max_tokens = 8000\nreader_extra = 1"),
    ('reader_text = "claude-haiku-5-5"\n', ""),
])
def test_models_refused(tmp_path, change):
    p = tmp_path / "p.toml"
    p.write_text("[models]\n" + GOOD.replace(*change), encoding="utf-8")
    with pytest.raises(ValueError):
        load_models(p)
def test_check_key_reports_presence_only(monkeypatch, capsys):
    from table_check.__main__ import main
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-value")
    assert main(["check-key"]) == 0
    out = capsys.readouterr().out
    assert out == "ANTHROPIC_API_KEY is set\n" and "not-a-real" not in out
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert main(["check-key"]) == 1 and capsys.readouterr().out == "ANTHROPIC_API_KEY is not set\n"
def test_check_key_call(monkeypatch, capsys):
    from table_check.__main__ import main
    import table_check.llm.client as client
    class AuthenticationError(Exception):
        status_code = 401
    pinged = []
    class Good:
        def ping(self, model, thinking): pinged.append((model, thinking))
    class Bad:
        def ping(self, model, thinking): raise AuthenticationError("message that must not be shown")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-value")
    monkeypatch.setattr(client, "make_client", lambda: Good())
    assert main(["check-key", "--call"]) == 0 and capsys.readouterr().out == "key works\n"
    assert pinged == [("claude-sonnet-5-5", "between_tools")]
    monkeypatch.setattr(client, "make_client", lambda: Bad())
    assert main(["check-key", "--call"]) == 1
    assert capsys.readouterr().out == "key check failed: AuthenticationError (HTTP 401)\n"
def test_sdk_retries_are_off(monkeypatch):
    import types
    from table_check.llm.client import AnthropicClient
    seen = {}
    fake = types.ModuleType("anthropic")
    fake.Anthropic = lambda **kw: seen.update(kw)
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    AnthropicClient()
    assert seen == {"max_retries": 0, "timeout": 180.0}
@pytest.mark.parametrize("text", ["[models]\nreader_image = 1\n", "not toml ["])
def test_check_key_call_with_a_bad_protocol(monkeypatch, capsys, tmp_path, text):
    from table_check.__main__ import main
    p = tmp_path / "p.toml"; p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-value")
    assert main(["check-key", "--call", "--protocol", str(p)]) == 2
    cap = capsys.readouterr()
    assert cap.out == "" and len(cap.err.strip().splitlines()) == 1 and "Traceback" not in cap.err
def test_check_key_call_with_no_protocol(monkeypatch, capsys, tmp_path):
    from table_check.__main__ import main
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-value")
    assert main(["check-key", "--call", "--protocol", str(tmp_path / "none.toml")]) == 2
    assert capsys.readouterr().err.startswith("protocol file not found")
def test_a_text_block_marked_for_the_cache():
    from table_check.llm.client import request_sha256
    req = replace(REQ, content=(TextBlock("<paper>\nP\n</paper>", cache=True), TextBlock("page")))
    assert build_params(req)["messages"][0]["content"] == [
        {"type": "text", "text": "<paper>\nP\n</paper>", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "page"}]
    assert TextBlock("page") == TextBlock("page", cache=False)
    assert request_sha256(req) != request_sha256(replace(req, content=(TextBlock("<paper>\nP\n</paper>"), TextBlock("page"))))
def test_request_hash_unchanged_without_the_marker():
    from table_check.llm.client import request_sha256
    import hashlib, json
    obj = {"model": REQ.model, "system": "S", "content": [
        {"png_sha256": hashlib.sha256(PNG).hexdigest(), "width": 1240, "height": 1754}, {"text": "page"}],
        "schema": {"type": "object"}, "max_tokens": 100, "effort": "low", "thinking": "disabled"}
    text = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert request_sha256(REQ) == hashlib.sha256(text.encode("utf-8")).hexdigest()
ROUTER = 'router = "claude-haiku-5-5"\nrouter_effort = "low"\nrouter_thinking = "disabled"\nrouter_max_tokens = 300\n'
def test_router_from_the_protocol():
    from table_check.llm.models import RouterModel, load_router
    assert load_router("protocol/protocol.toml") == RouterModel("claude-haiku-5-5", "low", "disabled", 300)
def test_router_keys_are_known_to_load_models(tmp_path):
    assert load_models(_write(tmp_path, GOOD + ROUTER)).reader_image == "claude-haiku-5-5"
@pytest.mark.parametrize("body, field", [
    (GOOD, "router: missing from [models]"),
    (GOOD + ROUTER.replace('router = "claude-haiku-5-5"', 'router = "claude-haiku-9"'), "router: not a model with a known price"),
    (GOOD + ROUTER.replace('router_effort = "low"', 'router_effort = "fast"'),
     "router_effort: not one of low, medium, high, xhigh, max"),
    (GOOD + ROUTER.replace('router_thinking = "disabled"', 'router_thinking = "none"'),
     "router_thinking: not one of adaptive, disabled, between_tools"),
    (GOOD + ROUTER.replace('router_effort = "low"', 'router_effort = "xhigh"'),
     "router_thinking: disabled is accepted only at effort high or below"),
    (GOOD + ROUTER.replace('"disabled"', '"between_tools"'),
     "router_thinking: between_tools is accepted only by claude-sonnet-5-5"),
    (GOOD + ROUTER.replace('router = "claude-haiku-5-5"', 'router = "claude-sonnet-5-5"'),
     "router_thinking: disabled is not accepted by claude-sonnet-5-5"),
    (GOOD + ROUTER.replace("router_max_tokens = 300", "router_max_tokens = 0"),
     "router_max_tokens: not an integer from 1 to 4000"),
    (GOOD + ROUTER + "router_extra = 1\n", "router_extra: unknown key in [models]"),
])
def test_router_refusals(tmp_path, body, field):
    from table_check.llm.models import load_router
    with pytest.raises(ValueError) as e:
        load_router(_write(tmp_path, body))
    assert str(e.value) == field


def test_send_streams_and_returns_the_final_message(monkeypatch):
    import types
    from table_check.llm.client import AnthropicClient
    streamed, created = [], []
    final = types.SimpleNamespace(
        content=[types.SimpleNamespace(type="thinking", text="x"), types.SimpleNamespace(type="text", text="the reply")],
        stop_reason="end_turn", model="claude-sonnet-5-5",
        usage=types.SimpleNamespace(input_tokens=11, output_tokens=22, cache_creation_input_tokens=None,
                                    cache_read_input_tokens=5))

    class Stream:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def get_final_message(self):
            return final
    fake_sdk = types.ModuleType("anthropic")
    fake_sdk.Anthropic = lambda **kw: types.SimpleNamespace(messages=types.SimpleNamespace(
        stream=lambda **k: (streamed.append(k), Stream())[1], create=lambda **k: created.append(k)))
    monkeypatch.setitem(sys.modules, "anthropic", fake_sdk)
    r = AnthropicClient().send(REQ)
    assert streamed == [build_params(REQ)] and created == []
    assert r == Reply("the reply", "end_turn", Usage(11, 22, 0, 5), "claude-sonnet-5-5")
