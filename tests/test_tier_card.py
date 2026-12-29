# tests/test_tier_card.py
import pytest
from table_check.model import Role
from table_check.params import Params
from table_check.runner import run_table
from table_check.tier import Verification, assign_tier
from table_check.card import build_card, render_card_html, QUESTION, FORBIDDEN
from tests.builders import reg1, tbl

L = {"*": .05, "**": .01}
def flagged(coef="0.01**", se="(0.02)"):
    t = reg1(coef, se, parens_hold="se", star_legend=L, tails=2, quote="* p < .05, ** p < .01; SE in parentheses")
    o = run_table(t, t, Params()); return o, o.flags[0]

GOOD = dict(reread_matches=True, innocent_explanation_found=False, correction_on_record=False, published_version=True)

def test_tier1_and_tier2():
    o, f = flagged()
    assert assign_tier(f, o, Verification(**GOOD)) == 1
    assert assign_tier(f, o, Verification(**GOOD, hypothesis_quote="H1: x raises y")) == 2   # crosses .05

def test_tier2_needs_crossing():
    o, f = flagged("0.03**", "(0.02)")           # max 2.33 > 1.96: does not cross .05
    assert assign_tier(f, o, Verification(**GOOD, hypothesis_quote="H1")) == 1

@pytest.mark.parametrize("field", list(GOOD))
def test_unknown_or_failed_verification_gives_no_tier(field):
    o, f = flagged()
    assert assign_tier(f, o, Verification(**{**GOOD, field: None})) is None

def test_card_contents_and_escaping():
    o, f = flagged()
    card = build_card(f, o.table, 1)
    assert ("x / M1 / coef", "0.01**") in card.cells and card.question == QUESTION
    html = render_card_html(card)
    assert "p &lt; .05" in html and "0.01**" in html and f.arithmetic.split()[0] in html
    assert html.count("<button") == 3

def test_card_does_not_show_the_tier_and_refuses_bad_input():
    o, f = flagged()
    html = render_card_html(build_card(f, o.table, 2))
    assert "tier" not in html.lower() and "No image is attached" in html
    assert "<img" in render_card_html(build_card(f, o.table, 2, crop_image="crops/T1.png"))
    with pytest.raises(ValueError): build_card(f, o.table, 2, crop_image="javascript:alert(1)")
    with pytest.raises(ValueError): build_card(f, o.table, 2, crop_image="https://example.org/x.png")
    with pytest.raises(ValueError): build_card(f, tbl("regression", [("y", "M1", Role.COEF, "1")]), 2)
def test_no_motive_wording_in_any_check_output():
    outs = [flagged()[1],
            *run_table(*(2 * [tbl("descriptive", [("F", "A", Role.MEAN, ".38"), ("F", "A", Role.SD, ".79"),
                ("F", "A", Role.N, "100")], binary_rows={"F": "1 = yes"})]), Params()).flags,
            *run_table(*(2 * [tbl("descriptive", [("T", "A", Role.MEAN, "5.19"), ("T", "A", Role.N, "28")],
                integer_rows={"T": 1})]), Params(missing_allowance=0.0)).flags]
    assert len(outs) == 3
    for f in outs:
        text = (f.arithmetic + f.trace).lower()
        assert not any(w in text for w in FORBIDDEN)

def test_verification_lines_are_listed_after_the_arithmetic():
    from dataclasses import replace
    from table_check.card import card_to_dict
    o, f = flagged()
    plain = build_card(f, o.table, None)
    assert plain.lines == () and "lines" not in card_to_dict(plain)        # old cards are unchanged
    lined = replace(build_card(f, o.table, 1), lines=("Blind re-read not completed.", "A <b> & c"))
    html = render_card_html(lined)
    assert card_to_dict(lined)["lines"] == ["Blind re-read not completed.", "A <b> & c"]
    assert '<ul class="verification"><li>Blind re-read not completed.</li><li>A &lt;b&gt; &amp; c</li></ul>' in html
    assert html.index("arithmetic") < html.index('class="verification"') < html.index('class="note"')
    assert "tier" not in html.lower()


def test_card_says_the_notes_were_read_differently():
    o, f = flagged()
    plain = build_card(f, o.table, None)
    assert plain.lines == () and "stated these notes differently" not in render_card_html(plain)
    card = build_card(f, o.table, None, notes_fields=["star_legend", "tails"])
    sentence = ("The two readings stated these notes differently: star_legend, tails. The arithmetic is shown "
                "under reading A's notes; the flag holds under the notes of each.")
    assert card.lines == (sentence,)
    assert sentence.replace("'", "&#x27;") in render_card_html(card)
    assert not any(s in sentence.lower() for s in FORBIDDEN)
