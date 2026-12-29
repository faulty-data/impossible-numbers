# tests/corpus/test_rules.py
from pathlib import Path
import pytest
from table_check.corpus.journals import journals_sha256
from table_check.corpus.rules import CC_LICENCES, VERSIONS, CorpusRules, load_corpus_rules
from tests.corpus.fixtures import write_protocol
def test_constants():
    assert CC_LICENCES == ("cc-by", "cc-by-sa", "cc-by-nd", "cc-by-nc", "cc-by-nc-sa", "cc-by-nc-nd", "public-domain")
    assert VERSIONS == ("publishedVersion", "acceptedVersion")
def test_rules_in_the_repository_protocol():
    j = Path("protocol/journals.toml")
    assert load_corpus_rules(Path("protocol/protocol.toml")) == CorpusRules(
        j, journals_sha256(j), "2000-01-01", "article", CC_LICENCES, ("publishedVersion",), 500, "example-seed-1")
def test_rules_from_a_written_protocol(tmp_path):
    r = load_corpus_rules(write_protocol(tmp_path, licences=("cc-by",)))
    assert (r.journals_path, r.licences, r.sample_size, r.seed) == (tmp_path / "journals.toml", ("cc-by",), 3, "s1")
def test_journal_list_edited_after_pinning(tmp_path):
    p = write_protocol(tmp_path)
    with open(tmp_path / "journals.toml", "a", encoding="utf-8", newline="\n") as f:
        f.write('\n[[journal]]\nname = "Late"\nopenalex_id = "S12"\nissn_l = "2222-2222"\n')
    with pytest.raises(ValueError, match="checksum"):
        load_corpus_rules(p)
@pytest.mark.parametrize("change", [
    ('journals_sha256 = "', 'journals_sha256 = "0'),
    ('"cc-by-sa", ', '"other-oa", '),
    ('"cc-by-sa", ', '"cc-by", '),                                               # a code twice
    ('licences = [', 'licences = [] #['),
    ('versions = ["publishedVersion"]', 'versions = ["submittedVersion"]'),
    ('sample_size = 3', 'sample_size = 0'),
    ('sample_size = 3', 'sample_size = true'),
    ('journals = "journals.toml"', 'journals = "../journals.toml"'),
    ('journals = "journals.toml"', 'journals = ""'),
    ('seed = "s1"', 'seed = "s1"\nextra = 1'),
    ('seed = "s1"\n', ''),
    ('from_date = "2000-01-01"', 'from_date = "2000-13-01"'),
    ('work_type = "article"', 'work_type = "review"'),
    ('seed = "s1"', 'seed = "a b"'),
])
def test_refused(tmp_path, change):
    p = write_protocol(tmp_path)
    p.write_text(p.read_text(encoding="utf-8").replace(*change), encoding="utf-8")
    with pytest.raises(ValueError):
        load_corpus_rules(p)
@pytest.mark.parametrize("change, message", [
    ('seed = "s1"', 'seed = "s1\\n"', ),
    ('from_date = "2000-01-01"', 'from_date = "2000-01-01\\n"'),
])
def test_a_trailing_newline_is_refused(tmp_path, change, message):
    p = write_protocol(tmp_path)
    p.write_text(p.read_text(encoding="utf-8").replace(change, message), encoding="utf-8")
    with pytest.raises(ValueError, match="seed must be|written YYYY-MM-DD"):
        load_corpus_rules(p)
