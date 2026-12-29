# tests/corpus/test_hand.py
from pathlib import Path
from types import SimpleNamespace
import pytest
from table_check.corpus.hand import HandRules, hand_slots, host_of, load_hand_rules, on_hand_host
from tests.corpus.fixtures import write_protocol

HOSTS = '["journals.sagepub.com", "read.dukeupress.edu", "onlinelibrary.wiley.com"]'


def _with(tmp_path, body, sample_size=100):
    proto = write_protocol(tmp_path, sample_size=sample_size)
    with open(proto, "a", encoding="utf-8", newline="\n") as f:
        f.write("\n[hand]\n" + body)
    return proto


def test_the_repository_protocol_names_the_hand_hosts():
    rules = load_hand_rules(Path("protocol/protocol.toml"))
    assert rules == HandRules(frozenset({
        "journals.sagepub.com", "read.dukeupress.edu", "onlinelibrary.wiley.com",
        # added by version 1.3 after the download trial of
        "jamanetwork.com", "tandfonline.com", "link.aps.org", "lifescied.org", "academic.oup.com",
        "sciencedirect.com", "journals.asm.org", "cambridge.org"}), 60)


def test_a_protocol_without_the_table_has_no_hand_rules(tmp_path):
    assert load_hand_rules(write_protocol(tmp_path)) is None


def test_a_good_table_loads(tmp_path):
    assert load_hand_rules(_with(tmp_path, f"hosts = {HOSTS}\npapers = 5\n")).papers == 5


@pytest.mark.parametrize("body, key", [
    (f"hosts = {HOSTS}\npapers = 5\nextra = 1\n", "hosts"),
    (f"hosts = {HOSTS}\n", "papers"),
    ("papers = 5\n", "hosts"),
    ("hosts = []\npapers = 5\n", "hosts"),
    ('hosts = "journals.sagepub.com"\npapers = 5\n', "hosts"),
    ("hosts = [3]\npapers = 5\n", "hosts"),
    ('hosts = ["Journals.SagePub.com"]\npapers = 5\n', "hosts"),
    ('hosts = ["www.example.org"]\npapers = 5\n', "hosts"),
    ('hosts = ["a.org", "a.org"]\npapers = 5\n', "hosts"),
    ('hosts = ["journals.sagepub.com."]\npapers = 5\n', "hosts"),
    ('hosts = ["1.2.3.4"]\npapers = 5\n', "hosts"),
    ('hosts = ["example.org:8443"]\npapers = 5\n', "hosts"),
    ('hosts = ["example.org/path"]\npapers = 5\n', "hosts"),
    (f"hosts = {HOSTS}\npapers = true\n", "papers"),
    (f"hosts = {HOSTS}\npapers = 5.0\n", "papers"),
    (f"hosts = {HOSTS}\npapers = -1\n", "papers"),
    (f"hosts = {HOSTS}\npapers = 100\n", "papers"),
])
def test_refusals(tmp_path, body, key):
    with pytest.raises(ValueError, match=key):
        load_hand_rules(_with(tmp_path, body))


@pytest.mark.parametrize("url, host", [
    ("https://journals.sagepub.com/doi/pdf/10.1/x", "journals.sagepub.com"),
    ("https://WWW.Example.org:8443/a", "example.org"),
    ("http://example.org/a", "example.org"),
    ("ftp://example.org/a", None), ("", None), (None, None), ("not a url", None),
    ("https://www.www.example.org/", "www.example.org"),
    ("https://[::1/x", None),
    ("https://journals.sagepub.com./x", "journals.sagepub.com"),
    ("https://www.journals.sagepub.com.:443/x", "journals.sagepub.com"),
])
def test_host_of(url, host):
    assert host_of(url) == host


RULES = HandRules(frozenset({"h.org"}), 2)


def _c(url): return SimpleNamespace(pdf_url=url)


def test_on_hand_host():
    assert on_hand_host(_c("https://www.h.org/a.pdf"), RULES)
    assert not on_hand_host(_c("https://x.org/a.pdf"), RULES) and not on_hand_host(_c(None), RULES)


def _world():
    urls = {"a": "https://h.org/1", "b": "https://x.org/2", "c": "https://h.org/3", "d": "https://h.org/4",
            "e": None}
    return ["e", "a", "b", "c", "d"], {k: _c(v) for k, v in urls.items()}


def test_hand_slots_take_the_first_hand_papers_in_order():
    order, by_id = _world()
    assert hand_slots(order, by_id, RULES) == ["a", "c"]


def test_hand_slots_with_no_quota_or_few_papers():
    order, by_id = _world()
    assert hand_slots(order, by_id, HandRules(frozenset({"h.org"}), 0)) == []
    assert hand_slots(order, by_id, HandRules(frozenset({"h.org"}), 9)) == ["a", "c", "d"]
