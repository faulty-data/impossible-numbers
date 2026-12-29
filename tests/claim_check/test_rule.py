import ast
from pathlib import Path

import pytest

from claim_check import borrowed
from claim_check.decide import effect_word, hold_back_word, why_no_effect
from claim_check.read import read_results
from claim_check.run import check_abstract, check_xml
from claim_check.sentences import split_sentences
from claim_check.settings import load_settings

ROOT = Path(__file__).resolve().parents[2]
S = load_settings()
NO_EFFECT = "OR 1.19, 95% CI 0.84-1.69"


def read(s):
    sentence, = split_sentences(s, S)
    return read_results(sentence, S)


def ratio(s):
    found, _ = read(s)
    assert len(found) == 1, found
    return found[0].estimate, found[0].low, found[0].high


def flags(s):
    return check_abstract(s, S)["flags"]


def only_reason(s, reason, n=1):
    got = check_abstract(s, S)
    assert got["flags"] == []
    assert got["not_tested"] == {reason: n}


# 1. sentences

@pytest.mark.parametrize("text,expected", [
    ("Risk rose by 1.5 points. It fell later.", ["Risk rose by 1.5 points.", "It fell later."]),
    ("Drug vs. Placebo was tested. It worked.", ["Drug vs. Placebo was tested.", "It worked."]),
    ("Some foods, e.g. Rice, were tested.", ["Some foods, e.g. Rice, were tested."]),
    ("The odds rose, OR 1.2, 95% C.I. 1.1 to 1.3. Then they fell.",
     ["The odds rose, OR 1.2, 95% C.I. 1.1 to 1.3.", "Then they fell."]),
    ("Results: The odds rose. Conclusions: They fell.", ["The odds rose.", "They fell."]),
    ("RESULTS The odds rose.", ["The odds rose."]),
    ("Results. The odds rose.", ["The odds rose."]),
    ("Results differed by site.", ["Results differed by site."]),
    ("They took vitamin D. The risk fell.", ["They took vitamin D.", "The risk fell."]),
    ("The risk fell (p = .01). 12 people left.", ["The risk fell (p = .01).", "12 people left."]),
    ("One open bracket (here. The next one.", ["One open bracket (here.", "The next one."]),
    ("No stop here\nA new paragraph", ["No stop here", "A new paragraph"]),
    ("", []), ("  \n ", []),
])
def test_sentences(text, expected):
    assert split_sentences(text, S) == expected


# 2. ratios

@pytest.mark.parametrize("name", S.ratio_names)
def test_every_ratio_name(name):
    assert ratio(f"It rose ({name} 1.19, 95% CI 0.84-1.69).") == ("1.19", "0.84", "1.69")


@pytest.mark.parametrize("s", [
    "It rose (OR = 1.19 [95% CI: 0.84 to 1.69]).",
    "It rose (OR: 1.19; 95%CI: 0.84, 1.69).",
    "It rose (OR 1.19, 95%CI 0.84\u20131.69).",
    "It rose (OR 1.19, 95% C.I. 0.84 - 1.69).",
    "It rose (odds ratio [OR], 1.19; 95% confidence interval [CI], 0.84\u20131.69).",
    "It rose (adjusted OR (95% CI) = 1.19 (0.84,1.69)).",
    "It rose, with an Odds Ratio of 1.19 (0.84-1.69, 95% CI).",
    "The OR per 10 units was 1.19 (95% CI 0.84\u22121.69).",
    "The OR in 65-year-old men was 1.19 (95% CI from 0.84 to 1.69).",
    "It rose (OR 1.19; p = 0.33; 95% CI 0.84-1.69).",
    "It rose for ages 0 to 5 (OR 1.19 for ages 0 to 5, 95% CI 0.84-1.69).",
    "It rose (OR 1.19 [0.5-2.5 cups], 95% CI 0.84-1.69).",
    "It rose (OR 1\u00b719, 95% CI 0\u00b784\u20131\u00b769).",
])
def test_ratio_forms(s):
    found, _ = read(s)
    got = [(r.estimate, r.low, r.high) for r in found if r.kind == "ratio"]
    assert got == [("1.19", "0.84", "1.69")]


def test_middle_dot_ten_is_a_decimal():
    assert ratio("It rose (OR 1\u00b725, 95% CI 1\u00b710\u20131\u00b750).") == ("1.25", "1.10", "1.50")


@pytest.mark.parametrize("s", [
    "Men or women 1.19 (95% CI 0.84-1.69) were seen.",
    "The log OR was 0.90 (95% CI 0.20-1.60).",
    "The change in HR was 0.5 (95% CI -0.3 to 1.3).",
    "The change in HR was 0.5 (95% CI \u22120.3 to 1.3).",
    "It fell (OR 0,80, 95% CI 0,70-0,90).",
    "It fell (OR 0,80, 95% CI 0,70 to 0,90).",
    "The mean difference was 0.5 (95% CI 0.2 to 1.3).",
    "The CORR 1.19 (95% CI 0.84-1.69) was high.",
    "The OR was, after a very long run of further words about the study, 1.19 (95% CI 0.84-1.69).",
])
def test_not_a_ratio(s):
    assert [r for r in read(s)[0] if r.kind == "ratio"] == []


def test_interval_beyond_the_window():
    s = "It rose (OR 1.19 " + "in all of the people " * 4 + "95% CI 0.84-1.69)."
    assert read(s)[0] == []


def test_second_interval_of_another_level_is_not_read():
    assert ratio("It rose (OR 1.25, 95% CI 1.05-1.49; 99% CI 0.95-1.60).") == ("1.25", "1.05", "1.49")


def test_level_carries_to_later_items():
    found, _ = read("Linked were age (OR 1.50, 95% CI 1.20-1.90) and sex (OR 1.10, 0.90-1.30).")
    assert [(r.low, r.high) for r in found] == [("1.20", "1.90"), ("0.90", "1.30")]


def test_estimate_may_equal_a_limit_by_rounding():
    assert ratio("It rose (OR 1.2, 95% CI 1.21-1.69).") == ("1.2", "1.21", "1.69")


# 3. p values

@pytest.mark.parametrize("s,expected", [
    ("p = .30", ("=", ".30")), ("P=0.30", ("=", "0.30")), ("p-value = 0.3", ("=", "0.3")),
    ("p > .05", (">", ".05")), ("p \u2265 .06", (">=", ".06")), ("p < .05", ("<", ".05")),
    ("p \u2264 .05", ("<=", ".05")), ("p = 3 \u00d7 10\u22124", ("=", "3e-4")),
])
def test_p_forms(s, expected):
    found, skipped = read(f"It rose ({s}).")
    assert [(r.op, r.value) for r in found] == [expected] and not skipped


@pytest.mark.parametrize("s", ["exp = 0.30", "log-P = 0.30", "p for interaction = 0.30", "pH = 0.30"])
def test_not_a_p(s):
    assert read(f"It rose ({s}).")[0] == []


# 4. no effect, with ties to the paper

@pytest.mark.parametrize("low,high,none", [
    ("0.84", "1.69", True), ("1.00", "1.69", False), ("0.99", "1.69", True), ("0.9", "1.5", True),
    ("1.0", "1.5", False), ("1", "2", False), ("0.5", "1.0", False), ("0.50", "1.00", False), ("0.5", "1", False),
    ("0.50", "1.01", True), ("0.999", "1.690", True), ("1.01", "1.69", False), ("0.50", "0.99", False),
])
def test_ratio_edges(low, high, none):
    est = f"{(float(low) + float(high)) / 2:.2f}"
    r = read(f"It rose (OR {est}, 95% CI {low}-{high}).")[0][0]
    assert bool(why_no_effect(r, S)) is none


@pytest.mark.parametrize("p,none", [
    ("p = .051", True), ("p = .054", True), ("p = .06", True), ("p = .05", False), ("p = .050", False),
    ("p = .049", False), ("p > .05", True), ("p > .20", True), ("p \u2265 .05", False), ("p \u2265 .06", True),
    ("p < .05", False), ("p < .5", False), ("p \u2264 .30", False), ("p = 0.1", False),
])
def test_p_edges(p, none):
    r = read(f"It rose ({p}).")[0][0]
    assert bool(why_no_effect(r, S)) is none


def test_low_p_bound_is_not_read():
    only_reason("It was associated with age (p > .01).", "p bound below .05")


# 5. the words

@pytest.mark.parametrize("word", S.hold_back)
def test_each_hold_back_word_stops(word):
    s = f"Tea was associated with sleep {word} here (p = .30)."
    assert hold_back_word(s, S)
    only_reason(s, "hold-back word")
    assert hold_back_word(s.upper(), S)


@pytest.mark.parametrize("word", [
    "note", "noted", "notably", "another", "nonetheless", "known", "knowledge", "normal", "nothing", "nonlinear",
    "unknown", "north", "candid", "button", "mayor", "tendon", "blacks", "different", "difference", "commonly",
    "failure", "1.10", "0.104", "190%", "0.90%", "exception", "independently",
])
def test_words_that_do_not_stop(word):
    s = f"Tea was associated with sleep {word} here (p = .30)."
    assert hold_back_word(s, S) is None
    assert len(flags(s)) == 1


@pytest.mark.parametrize("s", ["a non-significant rise", "a non significant rise", "a nonsignificant rise"])
def test_non_as_a_prefix(s):
    assert hold_back_word(s, S)


@pytest.mark.parametrize("s,states", [
    ("significantly", True), ("Significant", True), ("predictor", True), ("predicted", True),
    ("risk factors for", True), ("three times as common", False), ("more likely", True), ("effectiveness", False),
    ("sometimes", False), ("timestamp", False), ("unpredicted", False), ("the rate was 5", False),
    ("ineffective", False),
])
def test_effect_words(s, states):
    assert bool(effect_word(s, S)) is states


def test_an_effect_word_is_needed():
    only_reason("The rate in men was 5 per 100 (p = .30).", "no effect word")


# 6. the flag

def test_one_flag_lists_every_no_effect_result():
    got = check_abstract("Tea (OR 1.50, 95% CI 1.20-1.90), milk (OR 1.10, 95% CI 0.90-1.30) and rice (p = .30) were "
                         "associated with sleep. Tea was popular.", S)
    assert got["tested"] == 1 and len(got["flags"]) == 1
    f = got["flags"][0]
    assert f["sentence"].startswith("Tea (OR 1.50") and f["sentence"].endswith("sleep.")
    assert [r["printed"] for r in f["results"]] == ["OR 1.10, 95% CI 0.90-1.30"]
    assert all(r["why"] for r in f["results"])


def test_no_flag_when_every_result_shows_an_effect():
    got = check_abstract("Tea was associated with sleep (OR 1.50, 95% CI 1.20-1.90, p < .001).", S)
    assert got == {"flags": [], "tested": 1, "not_tested": {"p not alone in its sentence": 1}}


# 7. not tested, counted

def test_reasons():
    only_reason("Tea was associated with sleep (OR 1.19, 0.84-1.69).", "no 95% level")
    only_reason("Tea was associated with sleep (OR 1.19, CI 0.84-1.69).", "no 95% level")
    only_reason("Tea was associated with sleep (OR 1.19, 80% CI 0.84-1.69).", "no 95% level")
    only_reason("Tea was associated with sleep (OR 2.19, 95% CI 0.84-1.69).", "estimate outside interval")
    only_reason("Tea was associated with sleep (beta 0.2, 95% CI -0.1 to 0.5).", "interval not of a named ratio")
    only_reason(f"Tea was associated with sleep (posterior {NO_EFFECT}).", "Bayesian words")
    only_reason(f"Tea was associated with sleep (Bayesian {NO_EFFECT}).", "Bayesian words")
    only_reason("Tea was associated with sleep " + "and work " * 80 + f"({NO_EFFECT}).", "sentence too long")
    only_reason(f"Was tea associated with sleep ({NO_EFFECT})?", "hold-back word")
    only_reason("Tea was associated with sleep (p = n/a).", "p not readable")
    only_reason("Tea is popular.", "no result read")


def test_a_skipped_result_leaves_the_others_tested():
    got = check_abstract("Tea (OR 2.19, 95% CI 0.84-1.69) and milk (OR 1.10, 95% CI 0.90-1.30) were associated with "
                         "sleep.", S)
    assert got["not_tested"] == {"estimate outside interval": 1} and got["tested"] == 1
    assert [r["printed"] for r in got["flags"][0]["results"]] == ["OR 1.10, 95% CI 0.90-1.30"]


XML = ("<?xml version='1.0' encoding='ISO-8859-1'?><article><front><article-meta>{}</article-meta></front>"
       "<body><p>Tea was associated with sleep (p = .40).</p></body></article>")


def test_xml():
    ab = ("<abstract><sec><title>Results</title><p>Tea was associated with sleep<xref ref-type='bibr'>3</xref> "
          "(<italic>p</italic> = .30\u2009).</p></sec></abstract>")
    for xml in (XML.format(ab), XML.format(ab).replace("ISO-8859-1", "UTF-8").encode()):
        got = check_xml(xml, S)
        assert [f["sentence"] for f in got["flags"]] == ["Tea was associated with sleep (p = .30 )."]
    assert check_xml(XML.format(""), S)["not_tested"] == {"no abstract": 1}
    for bad in ("", "<article>", "plain", b"\xff\xfe\x00", None):
        assert check_xml(bad, S) == {"flags": [], "tested": 0, "not_tested": {"XML not readable": 1}}


@pytest.mark.parametrize("text", [
    None, "", "((((", "p = ", "OR", "OR 1.2 (95% CI", "p = 9e999999999999", "p = 1e-999999999999", "95% CI 1-", "\x00", "%" * 700,
    "OR " + "9" * 500 + " (95% CI 0.1-" + "9" * 500 + ") associated.", "\u0663 p = \u0663", "OR \u0661.\u0662 (95% CI \u0660.\u0669-\u0661.\u0665)",
])
def test_odd_text_never_raises(text):
    assert check_abstract(text, S)["flags"] == []


# the reader code copied from text_check is the registered code, word for word

def _definitions(path):
    out = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            out[node.name] = ast.dump(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            out[ast.unparse(target)] = ast.dump(node)
    return out


def test_borrowed_code_is_unchanged():
    original = _definitions(ROOT / "src/text_check/extract.py") | _definitions(ROOT / "src/text_check/jats.py")
    copy = _definitions(Path(borrowed.__file__))
    assert copy and {k: original.get(k) for k in copy} == copy


def test_a_p_is_tested_only_when_it_is_the_one_result_of_its_sentence():
    assert check_abstract("The drug significantly improved sleep (p = 0.23).", S)["flags"]
    two = check_abstract("Scores significantly improved in men (p = 0.01) and in women (p = 0.40).", S)
    assert two["flags"] == [] and two["not_tested"] == {"p not alone in its sentence": 2}
    lost = check_abstract("Scores significantly improved in men (P P = 0.40).", S)
    assert lost["flags"] == []
    mixed = check_abstract("Tea was associated with sleep (OR 1.10, 95% CI 0.84-1.45, p = 0.40).", S)
    assert [r["printed"] for r in mixed["flags"][0]["results"]] == ["OR 1.10, 95% CI 0.84-1.45"]


def test_sentences_run_together_without_a_space_are_parted():
    from claim_check.sentences import split_sentences
    got = split_sentences("The ratio was 1.20 in the late group.This study found more. See www.Example.org and "
                          "J.Smith and 0.5.Then.", S)
    assert got[0] == "The ratio was 1.20 in the late group." and got[1] == "This study found more."
    assert len(got) == 3


def test_words_that_only_describe_a_direction_state_no_effect():
    for s in ("Tea drinking decreased from 40% to 30% (OR 0.64, 95% CI 0.33-1.22).",
              "Two surveys examined the predictive role of tea (OR 1.90, 95% CI 0.80-4.50).",
              "Coffee had an effect in the same direction and was associated with sleep (OR 1.50, 95% CI 0.80-2.80)."):
        assert check_abstract(s, S)["flags"] == []


def test_a_ratio_with_its_own_small_p_is_not_tested():
    got = check_abstract("Tea was associated with sleep (OR 1.60, 95% CI 0.94-2.72, p = 0.036).", S)
    assert got["flags"] == [] and got["not_tested"].get("interval and its own p disagree") == 1
    got = check_abstract("Tea was associated with sleep (OR 1.06, 95% CI 0.99-1.13, p = 0.05).", S)
    assert got["flags"] == []
    got = check_abstract("Tea was associated with sleep (RR 0.25; 95% CI 0.05-1.30; P < .01).", S)
    assert got["flags"] == []
    got = check_abstract("Tea was associated with sleep (OR 1.10, 95% CI 0.84-1.45, p = 0.40).", S)
    assert len(got["flags"]) == 1


def test_a_claim_that_changes_strength_inside_the_sentence_is_not_tested():
    got = check_abstract("Tea drinkers were more likely to nap (odds ratio 1.40, 95% CI 0.95-2.05) and significantly "
                         "more likely to read (odds ratio 2.00, 95% CI 1.15-3.50).", S)
    assert got["flags"] == [] and got["not_tested"] == {"claim changes inside the sentence": 1}
    got = check_abstract("Tea (OR 1.50, 95% CI 1.20-1.90) and coffee (OR 1.10, 95% CI 0.84-1.45) were significantly "
                         "associated with sleep.", S)
    assert len(got["flags"]) == 1


def test_layouts_that_must_not_be_flagged():
    # a bullet used as a decimal point: 1•00 is a tie and is never flagged
    assert check_abstract("Tea was associated with sleep (HR: 2•40; 95%CI: 1•00-6•10).", S)["flags"] == []
    # a p printed before its ratio
    got = check_abstract("Tea (P=0.03, OR 0.98, 95% CI 0.96-1.01) significantly contributed.", S)
    assert got["flags"] == [] and got["not_tested"].get("interval and its own p disagree") == 1
    # "risk factors" as a plain noun states no effect
    assert check_abstract("After allowing for other risk factors, the relative risk of poor sleep was 2.10 (95% CI, 0.85-5.20).",
                          S)["flags"] == []
    assert check_abstract("Smoking was a risk factor for relapse (HR 1.20, 95% CI 0.88 to 1.64).", S)["flags"]
