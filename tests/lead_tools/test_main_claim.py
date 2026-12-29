"""Step F. The paper here is invented."""
import pytest

from lead_tools.main_claim import check_main_claim
from tests.lead_tools.builders import lead

SENTENCE = "Outcome A was higher (AOR 1.19)"


def xml(abstract="", title="An invented study", body="", back="", extra=""):
    return (f"<article><front><article-meta><title-group><article-title>{title}</article-title></title-group>"
            f"<abstract>{abstract}</abstract></article-meta></front><body>{body}</body><back>{back}</back>"
            f"{extra}</article>")


def made(quote=SENTENCE, **changes):
    return lead(main_claim={"where": "abstract", "quote": quote}, **changes)


def result(paper, quote=SENTENCE, standing=(0,), **changes):
    return check_main_claim(made(quote, **changes), paper, standing)["result"]


@pytest.mark.parametrize("paper", [
    xml(abstract=f"<p>{SENTENCE}.</p>"),
    xml(abstract=f"<sec><title>Results</title><p>Outcome A was <italic>higher</italic> (AOR 1.19).</p></sec>"),
    xml(title=SENTENCE),
    xml(body=f"<sec><title>CONCLUSIONS and limits</title><p>{SENTENCE}.</p></sec>"),
    xml(body=f"<sec><title>Discussion</title><sec><title>Conclusion</title><p>{SENTENCE}</p></sec></sec>"),
])
def test_linked_from_each_place(paper):
    assert result(paper) == "linked"


@pytest.mark.parametrize("paper", [
    xml(body=f"<sec><title>Results</title><p>{SENTENCE}.</p></sec>"),
    xml(back=f"<ref-list><ref><mixed-citation><article-title>{SENTENCE}</article-title></mixed-citation></ref>"
             "</ref-list>"),
    xml(extra=f"<sub-article><front-stub><abstract><p>{SENTENCE}</p></abstract></front-stub></sub-article>"),
    xml(abstract="<p>Outcome A was higher</p>", title="(AOR 1.19)"),
])
def test_the_sentence_elsewhere_does_not_link(paper):
    assert result(paper).startswith("not linked by code: the sentence is not in")


@pytest.mark.parametrize("sentence", [
    "Outcome A was higher (AOR 11.19)", "Outcome A was higher (AOR 1.190)", "Outcome A was higher (AOR 1.2)",
    "Outcome A was higher (AOR -1.19)", "Outcome A was higher", "Outcome A was higher (1.19.3)",
])
def test_the_number_must_have_the_same_printed_digits(sentence):
    assert result(xml(abstract=f"<p>{sentence}</p>"), sentence).startswith("not linked by code: no number")


def test_printed_digits_come_from_the_input_quote():
    claims = lead()["claims"]
    claims[0]["quotes"] = ["AOR 1.20", "p = .016"]
    claims[0]["inputs"] = {"estimate": {"value": 1.2, "quote": 0}}
    same, other = "Higher (AOR 1.20)", "Higher (AOR 1.2)"
    assert result(xml(abstract=same), same, claims=claims) == "linked"
    assert result(xml(abstract=other), other, claims=claims).startswith("not linked by code")


def test_the_level_of_an_interval_is_not_a_link():
    claims = lead()["claims"]
    claims[0]["quotes"] = ["95% CI 0.84–1.69", "p = .016"]
    claims[0]["inputs"] = {"level": {"value": 95, "quote": 0}}
    sentence = "Higher (95% CI)"
    assert result(xml(abstract=sentence), sentence, claims=claims).startswith("not linked by code")


def test_only_claims_that_stand_count():
    paper = xml(abstract=SENTENCE)
    assert result(paper, standing=[]) == "not linked by code: no claim stands"
    assert result(paper, standing=[1]) == "not linked by code: no claim stands"


def test_without_step_b_the_result_does_not_pass_the_gate():
    assert result(xml(abstract=SENTENCE), standing=None) == "linked (recompute not run)"
    assert result(xml(), standing=None).startswith("not linked by code")


def test_no_main_claim_and_unreadable_xml():
    assert check_main_claim(lead(main_claim=None), xml(), [0])["result"].startswith("not linked by code: the lead")
    for bad in (None, "<article><abstract>"):
        assert result(bad).startswith("not linked by code: the XML")


def test_with_claim_results_only_clean_claims_link():
    paper = xml(abstract=SENTENCE)
    claims = lead()["claims"] * 2

    def linked(*answers, standing=(0, 1)):
        return result(paper, standing=standing, claims=claims, claim_results=[{"innocent": a} for a in answers])

    assert linked("blocked", "clean") == "linked"
    assert linked("blocked", "not tried") == "not linked by code: no claim that stands is clean"
    assert linked("clean", "blocked", standing=(1,)) == "not linked by code: no claim that stands is clean"


# Linking by the row's own label, for abstracts that name the factor and print no number.
@pytest.mark.parametrize("sentence, row, linked", [
    ("Being 51–60 years old and being among the gardeners predicted tea drinking.", "51-60", True),
    ("Being 51–60 years old and being among the gardeners predicted tea drinking.", "Gardener", True),
    ("Tea, CupX2 and cake were associated with sleep.", "CupX2 (per day)", True),
    ("Scores of gardening and reading were higher than usual.", "Gardening", True),
    ("Age between 151–60 years was a predictor.", "51-60", False),
    ("The total score was higher in the first group.", "Total score", False),
    ("Men were at higher risk.", "Male", False),
    ("Depressive symptoms were common.", "Depression", False),
])
def test_a_sentence_is_linked_by_a_telling_part_of_the_row_label(sentence, row, linked):
    from lead_tools.main_claim import _names_the_row
    assert _names_the_row(sentence, row) is linked
