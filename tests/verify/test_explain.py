import pytest

from table_check.checks.base import CheckType
from table_check.model import Role
from table_check.params import Params
from table_check.reading.reply import InvalidReply
from table_check.runner import run_table
from table_check.verify.explain import NOTE_FIELDS, apply_note_change, explanation_clears, parse_note_value
from tests.builders import tbl

# A mean of whole-number answers from the row's own 10 people: 2.35 cannot be a total divided by 10.
GRIM = tbl("descriptive", [("Score", "All", Role.MEAN, "2.35"), ("Score", "All", Role.N, "10"),
                           ("Age", "All", Role.MEAN, "3.1"), ("Age", "All", Role.N, "10")],
           integer_rows={"Score": 1, "Age": 1})


def grim_flag():
    out = run_table(GRIM, GRIM, Params())
    (f,) = [f for f in out.flags if f.check == CheckType.GRIM]
    return f


def clears(field, value):
    return explanation_clears(grim_flag(), GRIM, GRIM, field, parse_note_value(field, value), Params())


def test_a_stated_sample_size_does_not_excuse_a_row_that_prints_its_own():
    """Review: the excuse "some answers were missing" with a sample size cannot clear a mean whose row
    prints its own N; that is the weak spot this code test closes."""
    assert not clears("n", "20")
    assert not clears("imputed", "false")


@pytest.mark.parametrize("field, value", [("weighted", "true"), ("imputed", "true"), ("integer_rows", "2")])
def test_a_note_under_which_the_mean_is_possible_or_untested_clears(field, value):
    # 2.35 = 47 / 20 when the score averages two items over 10 people.
    assert clears(field, value)


def test_values_are_parsed_strictly():
    assert parse_note_value("n", "1,050") == 1050
    assert parse_note_value("tails", "1") == 1 and parse_note_value("weighted", "True") is True
    assert parse_note_value("star_legend", "*=0.10; **=0.05") == {"*": 0.10, "**": 0.05}
    assert parse_note_value("coef_scale", "Odds_Ratio") == "odds_ratio"
    for field, value in [("n", "0"), ("n", "-3"), ("ci_level", "95"), ("tails", "3"), ("star_legend", "*"),
                         ("binary_rows", "yes"), ("colour", "red"), ("n", None), ("n", "  ")]:
        with pytest.raises(InvalidReply):
            parse_note_value(field, value)
    assert "n" in NOTE_FIELDS and "quote" not in NOTE_FIELDS


def test_apply_note_change_touches_only_the_flagged_rows():
    t = apply_note_change(GRIM, ("Score",), "integer_rows", 3)
    assert t.notes.integer_rows == {"Score": 3, "Age": 1}
    t = apply_note_change(GRIM, ("Score",), "n", 40)
    assert (t.notes.n, t.notes.n_scope) == (40, "all_rows")
    t = apply_note_change(tbl("descriptive", [("Male", "All", Role.MEAN, "0.5")], binary_rows={"Male": "x", "Old": "y"}),
                          ("Male",), "binary_rows", "no")
    assert t.notes.binary_rows == {"Old": "y"}
