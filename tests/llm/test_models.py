import pytest
from table_check.llm.models import VerifyModels, load_models, load_verify_models

VERIFY = ('reread = "claude-opus-5-5"\nreread_effort = "medium"\nreread_thinking = "adaptive"\n'
          'reread_max_tokens = 32000\ninnocent_first = "claude-sonnet-5-5"\ninnocent_second = "claude-opus-5-5"\n'
          'innocent_effort = "high"\ninnocent_thinking = "adaptive"\ninnocent_max_tokens = 8000\n'
          'paper_max_chars = 200000\n')
READERS = ('reader_image = "claude-sonnet-5-5"\nreader_text = "claude-sonnet-5-5"\nreader_effort = "medium"\n'
           'reader_thinking = "between_tools"\nreader_max_tokens = 32000\n')


def _write(tmp_path, body):
    p = tmp_path / "p.toml"
    p.write_text("[models]\n" + body, encoding="utf-8")
    return p


def test_verify_models_loaded_from_the_protocol():
    assert load_verify_models("protocol/protocol.toml") == VerifyModels(
        "claude-fable-5-2", "medium", "adaptive", 32000,          # version 2.1, section D
        "claude-sonnet-5-5", "claude-fable-5-2", "high", "adaptive", 8000, 200000)
    load_models("protocol/protocol.toml")


def test_verify_models_load_from_a_file(tmp_path):
    assert load_verify_models(_write(tmp_path, READERS + VERIFY)).paper_max_chars == 200000


@pytest.mark.parametrize("key", ["reread", "reread_effort", "reread_thinking", "reread_max_tokens", "innocent_first",
                                 "innocent_second", "innocent_effort", "innocent_thinking", "innocent_max_tokens",
                                 "paper_max_chars"])
def test_verify_models_refuse_a_missing_key(tmp_path, key):
    body = "".join(l + "\n" for l in VERIFY.splitlines() if not l.startswith(key + " "))
    with pytest.raises(ValueError, match=key + ": missing"):
        load_verify_models(_write(tmp_path, READERS + body))


def test_verify_models_refuse_disabled_thinking_on_opus(tmp_path):
    with pytest.raises(ValueError, match="reread_thinking"):
        load_verify_models(_write(tmp_path, READERS + VERIFY.replace('reread_thinking = "adaptive"',
                                                                     'reread_thinking = "disabled"')))
    with pytest.raises(ValueError, match="innocent_thinking"):
        load_verify_models(_write(tmp_path, READERS + VERIFY.replace('innocent_thinking = "adaptive"',
                                                                     'innocent_thinking = "disabled"')))


@pytest.mark.parametrize("change", [
    ('reread = "claude-opus-5-5"', 'reread = "claude-nobody"'),
    ('reread_effort = "medium"', 'reread_effort = "huge"'),
    ('innocent_effort = "high"', 'innocent_effort = "huge"'),
    ('innocent_thinking = "adaptive"', 'innocent_thinking = "sometimes"'),
    ('reread_max_tokens = 32000', 'reread_max_tokens = 0'),
    ('innocent_max_tokens = 8000', 'innocent_max_tokens = "8000"'),
    ('paper_max_chars = 200000', 'paper_max_chars = 0'),
    ('paper_max_chars = 200000', 'paper_max_chars = true'),
    ('innocent_second = "claude-opus-5-5"', 'innocent_second = 5'),
])
def test_verify_models_refused(tmp_path, change):
    with pytest.raises(ValueError):
        load_verify_models(_write(tmp_path, READERS + VERIFY.replace(*change)))


def test_unknown_keys_are_still_refused(tmp_path):
    with pytest.raises(ValueError, match="unknown key"):
        load_models(_write(tmp_path, READERS + VERIFY + "extra = 1\n"))
