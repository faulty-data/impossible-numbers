from dataclasses import replace

from table_check.checks.base import CheckType, Flag
from table_check.llm.client import ImageBlock, TextBlock
from table_check.llm.models import VerifyModels
from table_check.model import CellKey, Role
from table_check.reading.prompts import SYSTEM_IMAGE, user_content_images
from table_check.reading.reply import REPLY_SCHEMA
from table_check.verify.reread import compare_reread, reread_request
from tests.builders import tbl

M = VerifyModels("claude-opus-5-5", "medium", "adaptive", 32000,
                 "claude-sonnet-5-5", "claude-opus-5-5", "high", "adaptive", 8000, 200000)
PARTS = [(b"\x89PNG one", 600, 400), (b"\x89PNG two", 600, 300)]

AGREED = tbl("regression", [
    ("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.032)"),
    ("Age at marriage", "Model 1", Role.COEF, "-0.41*"), ("Age at marriage", "Model 1", Role.PAREN, "(0.20)"),
])


def flag(*keys) -> Flag:
    return Flag(CheckType.STARS, "P1", "T1", tuple(CellKey(*k) for k in keys), "z = 5.72", "trace")


AGE = flag(("Age", "Model 1", Role.COEF), ("Age", "Model 1", Role.PAREN))


def reread(*cells, kind="regression", **kw):
    return tbl(kind, list(cells), **kw)


def test_the_reread_request_does_not_depend_on_the_flag():
    # The request takes only the crops and the settings: there is no way to hand it the flag.
    assert reread_request(PARTS, M) == reread_request(list(PARTS), M)
    import inspect
    assert list(inspect.signature(reread_request).parameters) == ["parts", "m"]


def test_reread_request_settings():
    req = reread_request(PARTS, M)
    assert (req.model, req.effort, req.thinking, req.max_tokens) == ("claude-opus-5-5", "medium", "adaptive", 32000)
    assert req.system == SYSTEM_IMAGE and req.schema == REPLY_SCHEMA
    assert req.content == user_content_images(PARTS)
    assert not any(isinstance(b, TextBlock) and "<paper>" in b.text for b in req.content)
    assert sum(isinstance(b, ImageBlock) for b in req.content) == 2
    one = reread_request(PARTS[:1], M)
    assert one.content == (ImageBlock(b"\x89PNG one", 600, 400),)


def test_matching_cells_match():
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.032)"),
               ("Age at marriage", "Model 1", Role.COEF, "-0.42*"))
    assert compare_reread(AGREED, r, AGE) == (True, None)


def test_a_different_value_is_not_a_match():
    r = reread(("Age", "Model 1", Role.COEF, "0.188***"), ("Age", "Model 1", Role.PAREN, "(0.032)"))
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 reads 0.188*** in the re-read")
    r = reread(("Age", "Model 1", Role.COEF, "0.1830***"), ("Age", "Model 1", Role.PAREN, "(0.032)"))
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 reads 0.1830*** in the re-read")
    long = "0.183" + "0" * 60
    r = reread(("Age", "Model 1", Role.COEF, long), ("Age", "Model 1", Role.PAREN, "(0.032)"))
    assert compare_reread(AGREED, r, AGE) == (False, f"cell Age / Model 1 reads {long[:40]} in the re-read")


def test_lost_stars_are_not_a_match():
    r = reread(("Age", "Model 1", Role.COEF, "0.183**"), ("Age", "Model 1", Role.PAREN, "(0.032)"))
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 reads 0.183** in the re-read")
    r = reread(("Age", "Model 1", Role.COEF, "0.183"), ("Age", "Model 1", Role.PAREN, "(0.032)"))
    assert compare_reread(AGREED, r, AGE)[0] is False


def test_a_missing_cell_is_not_a_match():
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"))
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 not in the re-read")
    r = reread(("Age", "Model 2", Role.COEF, "0.183***"), ("Age", "Model 2", Role.PAREN, "(0.032)"),
               ("Sex", "Model 1", Role.COEF, "0.5"))
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 not in the re-read")


def test_labels_written_another_way_are_paired():
    f = flag(("Age at marriage", "Model 1", Role.COEF))
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age at marriageb", "Model 1", Role.COEF, "−0.41*"))
    assert compare_reread(AGREED, r, f) == (True, None)
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("age  at marriage", "MODEL 1", Role.COEF, "-0.41*"))
    assert compare_reread(AGREED, r, f) == (True, None)


def test_a_paren_cell_is_found_as_an_se():
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.SE, "(0.032)"))
    assert compare_reread(AGREED, r, AGE) == (True, None)
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.T, "(0.032)"))
    assert compare_reread(AGREED, r, AGE) == (True, None)
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.SE, "(0.033)"))
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 reads (0.033) in the re-read")
    # A flag raised on the resolved table names the paren cell by its resolved role.
    resolved = flag(("Age", "Model 1", Role.COEF), ("Age", "Model 1", Role.SE))
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.032)"))
    assert compare_reread(AGREED, r, resolved) == (True, None)
    # Two candidates at the position: every one must read the same.
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.SE, "(0.032)"),
               ("Age", "Model 1", Role.T, "[5.72]"))
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 reads [5.72] in the re-read")
    # A p-value or a mean at the position is not a candidate.
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.P, "0.032"))
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 not in the re-read")


TRUTH = tbl("regression", [
    ("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.SE, "(0.032)"),
    ("Age", "Model 1", Role.T, "[5.72]"), ("Sex", "Model 1", Role.COEF, "0.41"),
    ("Sex", "Model 1", Role.P, "(0.210)"),
])


def test_an_se_cell_is_found_as_a_paren():
    # A table whose notes resolved its paren cells (a synthetic truth table) against a re-read that
    # wrote what the page prints: values in parentheses or brackets as paren cells.
    f = flag(("Age", "Model 1", Role.COEF), ("Age", "Model 1", Role.SE))
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.032)"))
    assert compare_reread(TRUTH, r, f) == (True, None)
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.033)"))
    assert compare_reread(TRUTH, r, f) == (False, "cell Age / Model 1 reads (0.033) in the re-read")
    t = flag(("Age", "Model 1", Role.COEF), ("Age", "Model 1", Role.T))
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "[5.72]"))
    assert compare_reread(TRUTH, r, t) == (True, None)
    p = flag(("Sex", "Model 1", Role.COEF), ("Sex", "Model 1", Role.P))
    r = reread(("Sex", "Model 1", Role.COEF, "0.41"), ("Sex", "Model 1", Role.PAREN, "(0.210)"))
    assert compare_reread(TRUTH, r, p) == (True, None)
    # A stacked page: the standard error read as a paren cell, the bracketed t statistic as a t cell.
    # The paren cell is the standard error's; the t cell is not taken for it.
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.032)"),
               ("Age", "Model 1", Role.T, "[5.72]"))
    assert compare_reread(TRUTH, r, f) == (True, None)
    # Every candidate at the position must read the same: two paren cells there, one of them other.
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.032)"),
               ("Age", "Model 1", Role.PAREN, "[5.72]"))
    assert compare_reread(TRUTH, r, f) == (False, "cell Age / Model 1 reads [5.72] in the re-read")
    # With no paren cell there, the t, CI and p cells at the position are the candidates.
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.CI_LOW, "[5.72]"))
    assert compare_reread(TRUTH, r, f) == (False, "cell Age / Model 1 reads [5.72] in the re-read")
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.P, "(0.032)"))
    assert compare_reread(TRUTH, r, f) == (True, None)
    # Nothing at the position, or only a mean there: not in the re-read.
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.MEAN, "0.032"))
    assert compare_reread(TRUTH, r, f) == (False, "cell Age / Model 1 not in the re-read")
    # A cell the re-read writes with the same resolved role is still looked up by that role first.
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.SE, "(0.032)"),
               ("Age", "Model 1", Role.PAREN, "(9.99)"))
    assert compare_reread(TRUTH, r, f) == (True, None)


def test_a_paren_cell_is_found_as_an_se_of_a_resolved_reread():
    # The agreed table keeps the paren role; the re-read's own notes resolved it.
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.SE, "(0.032)"))
    assert compare_reread(AGREED, r, AGE) == (True, None)
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.SE, "(0.031)"))
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 reads (0.031) in the re-read")


def test_another_table_is_not_a_match():
    # I1: the kind is the reader's choice, so it does not make "another table"; the cells decide.
    r = reread(("Age", "Model 1", Role.MEAN, "0.183***"), kind="descriptive")
    assert compare_reread(AGREED, r, AGE) == (False, "cell Age / Model 1 not in the re-read")
    r = reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.032)"),
               kind="descriptive")
    assert compare_reread(AGREED, r, AGE) == (True, None)
    r = replace(reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.032)")),
                paper_id="P2")
    assert compare_reread(AGREED, r, AGE) == (False, "the re-read names another table")
    r = replace(reread(("Age", "Model 1", Role.COEF, "0.183***"), ("Age", "Model 1", Role.PAREN, "(0.032)")),
                table_id="T2")
    assert compare_reread(AGREED, r, AGE) == (False, "the re-read names another table")


# C1: a lost bound, percent sign or minus is a reading difference; unparsed cells match only as printed.
ONE = flag(("Age", "Model 1", Role.COEF))


def _one(agreed_raw, reread_raw):
    a = tbl("regression", [("Age", "Model 1", Role.COEF, agreed_raw)])
    r = reread(("Age", "Model 1", Role.COEF, reread_raw))
    return compare_reread(a, r, ONE)


import pytest  # noqa: E402


@pytest.mark.parametrize("a, b", [
    ("<0.001", "0.001"), (">0.10", "0.10"), ("12%", "12"), ("-0.00", "0.00"), ("n/a", "ns"),
    ("<0.001", "<=0.001"), ("1.2e3", "1.2"), ("0.183**", "0.183*"),
])
def test_a_printed_difference_is_not_a_match(a, b):
    assert _one(a, b) == (False, f"cell Age / Model 1 reads {b} in the re-read")
    assert _one(b, a) == (False, f"cell Age / Model 1 reads {a} in the re-read")


@pytest.mark.parametrize("a, b", [
    ("<0.001", "< 0.001"), ("12%", "12 %"), ("−0.00", "-0.00"), ("n/a", "n/a"), ("n  /a", "n /a"),
    ("0.183∗∗", "0.183**"),
])
def test_the_same_print_is_a_match(a, b):
    assert _one(a, b) == (True, None)


def test_unparsed_cells_match_only_when_printed_alike():
    assert _one("n/a", "N/A")[0] is False
    assert _one("—", "–")[0] is False


@pytest.mark.parametrize("a, b", [("0.12\u2020", "0.12"), ("0.12\u2020", "0.12\u2021"), ("0.12+", "0.12")])
def test_a_lost_or_changed_marker_is_not_a_match(a, b):
    assert _one(a, b) == (False, f"cell Age / Model 1 reads {b} in the re-read")
    assert _one(b, a) == (False, f"cell Age / Model 1 reads {a} in the re-read")


def test_brackets_must_match():
    assert _one("(0.12)", "0.12")[0] is False
    assert _one("0.12", "(0.12)")[0] is False
    assert _one("[0.12]", "(0.12)")[0] is False
    assert _one("(0.12)", "(0.12)") == (True, None)


def test_look_alike_stars_still_match():
    from table_check.parse import ASTERISK_LIKE
    for star in ASTERISK_LIKE:
        assert _one(f"0.12{star}{star}", "0.12**") == (True, None), star
