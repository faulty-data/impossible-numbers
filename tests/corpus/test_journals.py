# tests/corpus/test_journals.py
import hashlib
from pathlib import Path
import pytest
from table_check.corpus.journals import Journal, JournalList, journals_sha256, load_journals
GOOD = ('[list]\nversion = "1"\nstatus = "DRAFT"\napproved_on = ""\nchecked_on = "2026-12-14"\n'
        'source = "https://api.openalex.org/sources"\n\n[[journal]]\nname = "Journal One"\n'
        'openalex_id = "S10"\nissn_l = "1111-1111"\n')
def test_draft_and_approved(tmp_path):
    p = tmp_path / "j.toml"; p.write_text(GOOD, encoding="utf-8")
    assert load_journals(p) == JournalList("1", "DRAFT", None, (Journal("Journal One", "S10", "1111-1111"),))
    p.write_text(GOOD.replace('"DRAFT"', '"APPROVED"').replace('approved_on = ""', 'approved_on = "2026-12-20"'),
                 encoding="utf-8")
    jl = load_journals(p)
    assert (jl.status, jl.approved_on) == ("APPROVED", "2026-12-20")
@pytest.mark.parametrize("change", [
    ('status = "DRAFT"', 'status = "FINAL"'),
    ('status = "DRAFT"', 'status = "APPROVED"'),                                  # approved with no date
    ('approved_on = ""', 'approved_on = "2026-12-20"'),                          # a draft with a date
    ('openalex_id = "S10"', 'openalex_id = "2495265100"'),
    ('issn_l = "1111-1111"', 'issn_l = "21937680"'),
    ('name = "Journal One"', 'name = ""'),
    ('issn_l = "1111-1111"\n', 'issn_l = "1111-1111"\nurl = "https://example.org"\n'),
    ('[[journal]]', '[[journal]]\nname = "Twin"\nopenalex_id = "S10"\nissn_l = "1111-1111"\n\n[[journal]]'),
    ('openalex_id = "S10"', 'openalex_id = "S10\\n"'),            # trailing newline
    ('issn_l = "1111-1111"', 'issn_l = "1111-1111\\n"'),
    ('name = "Journal One"', 'name = " Journal One"'),                       # padded name
    ('name = "Journal One"', 'name = "Journal One "'),
    ('[[journal]]', '[[journal]]\nname = "Twin"\nopenalex_id = "S1"\nissn_l = "1111-1111"\n\n[[journal]]'),  # duplicate ISSN-L
])
def test_refused(tmp_path, change):
    p = tmp_path / "j.toml"; p.write_text(GOOD.replace(*change), encoding="utf-8")
    with pytest.raises(ValueError):
        load_journals(p)
