# tests/corpus/test_usdata.py
import hashlib, shutil
from pathlib import Path
import pytest
from table_check.corpus.usdata import (CLASSES, Screen, UsTermsChanged, load_us_priority, load_us_terms,
                                       screen_paper)
from tests.corpus.fixtures import write_protocol
TERMS = load_us_terms(Path("protocol/us_terms.toml"))
STATES = ("Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware Florida Georgia Hawaii Idaho "
          "Illinois Indiana Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts Michigan Minnesota "
          "Mississippi Missouri Montana Nebraska Nevada Ohio Oklahoma Oregon Pennsylvania Tennessee Texas Utah "
          "Vermont Virginia Wisconsin Wyoming").split() + [
          "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Rhode Island",
          "South Carolina", "South Dakota", "Washington State", "West Virginia", "District of Columbia"]
def test_the_repository_word_list():
    p = Path("protocol/us_terms.toml")
    assert (TERMS.version, TERMS.sha256) == ("1", hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest())
    assert len(STATES) == 51 and set(STATES) <= set(TERMS.us)
    for t in ("US", "United States", "American", "Add Health", "NLSY", "NCVS", "UCR", "NIBRS", "GSS", "PSID", "NSDUH",
              "Monitoring the Future", "Fragile Families", "Chicago"):
        assert t in TERMS.us, t
    assert "Washington" not in TERMS.us and "Black" not in TERMS.us and "Canada" in TERMS.other
    assert dict(TERMS.unless)["Georgia"][0] == "Tbilisi" and CLASSES == ("us", "not_us", "unclear")
def test_the_repository_protocol_names_the_word_list():
    p = load_us_priority(Path("protocol/protocol.toml"))
    assert p.us_first is False and p.terms == TERMS
def test_a_protocol_without_the_table_has_no_us_priority(tmp_path):
    assert load_us_priority(write_protocol(tmp_path)) is None
def _with(tmp_path, terms_text=None, us_first="true", sha=None):
    proto = write_protocol(tmp_path)
    text = terms_text if terms_text is not None else Path("protocol/us_terms.toml").read_text(encoding="utf-8")
    (tmp_path / "us_terms.toml").write_text(text, encoding="utf-8", newline="\n")
    sha = sha or hashlib.sha256(text.encode("utf-8")).hexdigest()
    with open(proto, "a", encoding="utf-8", newline="\n") as f:
        f.write(f'\n[us_priority]\nterms = "us_terms.toml"\nterms_sha256 = "{sha}"\nus_first = {us_first}\n')
    return proto
def test_a_list_changed_after_pinning_is_refused(tmp_path):
    proto = _with(tmp_path, sha="0" * 64)
    with pytest.raises(UsTermsChanged, match="changed after it was pinned"):
        load_us_priority(proto)
GOOD = Path("protocol/us_terms.toml").read_text(encoding="utf-8")
@pytest.mark.parametrize("text, us_first", [
    (GOOD, '"yes"'),
    (GOOD.replace('version = "1"', 'version = ""'), "true"),
    (GOOD.replace('  "Canada", ', '  "Canada", "Texas", '), "true"),                   # a word in both lists
    (GOOD.replace('"Monitoring the Future",', '"Monitoring the Future", "Chicago",'), "true"),   # a word twice
    (GOOD.replace('term = "GSS"', 'term = "Gotham"'), "true"),                          # unless for a word not in us
    (GOOD + "\n[extra]\nterms = []\n", "true"),
    (GOOD.replace('"US", ', '"", '), "true"),
])
def test_word_lists_refused(tmp_path, text, us_first):
    with pytest.raises(ValueError):
        load_us_priority(_with(tmp_path, text, us_first))
@pytest.mark.parametrize("title, cls, us, other", [
    ("Neighborhood violence in Chicago", "us", ("Chicago",), ()),
    ("Arrests in Georgia and Florida", "us", ("Florida", "Georgia"), ()),
    ("Policing in Tbilisi, Georgia", "not_us", (), ("Tbilisi",)),                   # the country, not the state
    ("Washington's model of policing", "unclear", (), ()),                         # a person, not a place
    ("Courts in Washington, DC", "us", ("Washington, DC",), ()),
    ("Black youth and police stops", "unclear", (), ()),                           # not a US signal on its own
    ("As argued in the American Journal of Sociology", "unclear", (), ()),           # a journal's name
    ("Latin American gangs", "unclear", (), ()),
    ("Crime in the Americas", "unclear", (), ()),
    ("Youth in Canada and the United States", "us", ("United States",), ("Canada",)),   # mixed counts as US
    ("Canadian adults in the General Social Survey", "not_us", (), ("Canadian",)),
    ("Evidence from Add Health", "us", ("Add Health",), ()),
    ("The NLSY97 cohort", "us", ("NLSY97",), ()),
    ("CRIME IN TEXAS", "us", ("Texas",), ()),                                      # a title in capitals
    ("Help us understand trust", "unclear", (), ()),
    ("Policing in India", "not_us", (), ("India",)),
    ("Prisons in New Mexico", "us", ("New Mexico",), ("Mexico",)),
    ("African American men and the police", "us", ("American",), ()),
    ("Courts in the US and the UK", "us", ("US",), ("UK",)),
    ("Trust in police", "unclear", (), ()),
    ("Policing in New England towns", "us", ("New England",), ("England",)),
    ("Published for the Population Association of America", "unclear", (), ()),       # a society's name
])
def test_the_screen(title, cls, us, other):
    assert screen_paper(title, None, TERMS) == Screen(cls, us, other)
def test_the_abstract_counts_and_a_missing_one_is_no_signal():
    assert screen_paper("Trust in police", "Data come from the NCVS.", TERMS) == Screen("us", ("NCVS",), ())
    assert screen_paper(None, None, TERMS) == Screen("unclear", (), ())
    assert screen_paper("Trust in police", "Survey of\u00a0Los\u00a0Angeles residents", TERMS).us == ("Los Angeles",)
