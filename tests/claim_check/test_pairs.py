import pytest

from claim_check.pairs import SAYS, Pair, decide_pair, judge, pair_readings
from claim_check.settings import load_settings

S = load_settings()
A = "Night work was associated with back pain."
B = "Night work was associated with dry skin."


def claim(quote, sentence=A, where="Table 2", label=""):
    return {"sentence": sentence, "outcome": "x", "row_label": label, "test_quote": quote, "test_where": where,
            "marked_not_significant": False}


def pairs(first, second):
    got, counted = pair_readings(first, second)
    return len(got), dict(counted)


# B3

def test_pair_same_numbers_same_order():
    assert pairs([claim("OR 1.19, 95% CI 0.84-1.69")], [claim("back pain OR 1.19 (95% CI 0.84 to 1.69)")]) == (1, {})
    assert pairs([claim("p = .31", A.replace(" was", "\u00a0 was"))], [claim("P=.31")]) == (1, {})


@pytest.mark.parametrize("other", ["OR 1.19, 95% CI 0.84-1.70", "95% CI 0.84-1.69, OR 1.19", "OR 1.19", "ns"])
def test_no_pair_when_the_numbers_or_their_order_differ(other):
    assert pairs([claim("OR 1.19, 95% CI 0.84-1.69")], [claim(other)]) == (0, {"the two readings quote different tests": 1})


def test_a_quote_without_a_number_pairs_only_with_the_same_quote():
    assert pairs([claim("Not significant.")], [claim("Not  significant.")]) == (1, {})
    assert pairs([claim("Not significant.")], [claim("ns")])[0] == 0
    assert pairs([claim("pain ns")], [claim("pain 4% ns")])[0] == 0


def test_two_candidate_pairs_are_not_taken():
    two = [claim("p = .31"), claim("t(88) = 1.02")]
    assert pairs(two, two) == (0, {"more than one candidate pair for the sentence": 1})
    assert pairs(two, two[:1]) == (1, {})
    assert pairs(two + [claim("p = .4", B)], two + [claim("p = .4", B)]) == (
        1, {"more than one candidate pair for the sentence": 1})


def test_a_sentence_of_one_reading_only_is_counted():
    assert pairs([claim("p = .31")], [claim("p = .31", B)]) == (0, {"sentence in one reading only": 2})
    assert pairs([], []) == (0, {})


# B4

def outcome(quote, second=None):
    flag, reason = judge(Pair(A, claim(quote), claim(second or quote)), S)
    assert flag == decide_pair(Pair(A, claim(quote), claim(second or quote)), S)
    assert (flag is None) == (reason is not None)
    return "flag" if flag else reason


@pytest.mark.parametrize("quote", [
    "OR 1.19, 95% CI 0.84-1.69", "back pain OR 1.19 (95% CI 0.84 to 1.69), p = .33",
    "OR 1.19, 95% CI 0.84\u20131.69; P = 0.051", "OR 1\u00b719 (95% CI 0\u00b784\u20131\u00b769)",
    "t(88) = 1.02, p = .31", "F(1, 120) = 0.84, p > .05", "p = .051", "OR 1.19 (0.84-1.69), p = .33",
    "pain 41.2% 39.0% ns", "pain 41.2% 39.0% NS", "t(88) = 1.02, n.s.", "t = 1.02, p = ns", "pain 41.2 39.0 n.s.",
    "The difference was non-significant", "pain nonsignificant", "t(88) = 1.02, p = .31, ns", "pain not significant",
    "pain ns; ns = not significant", "pain 41.2 39.0 a\na Not significant.", "pain 41.2 39.0a\na Not significant.",
])
def test_no_effect_is_a_flag(quote):
    assert outcome(quote) == "flag"


SHOWS = "a result in the quote shows an effect or could"


@pytest.mark.parametrize("quote,reason", [
    ("OR 1.39, 95% CI 1.04-1.69", SHOWS), ("OR 1.30, 95% CI 1.00-1.69", SHOWS), ("OR 0.80, 95% CI 0.60-1.0", SHOWS),
    ("p = .05", SHOWS), ("p = .050", SHOWS), ("p = .049", SHOWS), ("p < .05", SHOWS),
    ("OR 1.19, 95% CI 0.84-1.69, p = .016", "interval and its own p disagree"),
    ("OR 1.19, 95% CI 0.84-1.69, p = .05", "interval and its own p disagree"),
    ("p = .03, OR 1.19, 95% CI 0.84-1.69", "interval and its own p disagree"),
    ("OR 1.19, 95% CI 0.84-1.69; aOR 1.39, 95% CI 1.04-1.69", SHOWS),
    ("p = .31 and p = .44", "more than one p in the quote"), ("p = .31 and p = .01", SHOWS),
    ("pain ns, sleep p = .01", SHOWS), ("ns, OR 1.39, 95% CI 1.04-1.69", SHOWS), ("ns (p = .05)", SHOWS),
    ("OR 1.19, 95% CI 0.84-1.69, p > .01", "test not readable"), ("p > .01", "test not readable"),
    ("OR 1.19 (0.84-1.69)", "test not readable"), ("OR 1.19, 90% CI 0.84-1.69", "test not readable"),
    ("pain 1.19 0.84 1.69 0.33", "test not readable"), ("b = 0.2, 95% CI -0.1 to 0.5", "test not readable"),
    ("OR (95% CI) crude, adjusted; pain 1.19 (0.84-1.69) 1.39 (1.04-1.69)", "test not readable"),
    ("the bins and means", "test not readable"), ("", "test not readable"), ("not significantly", "test not readable"),
])
def test_not_a_flag(quote, reason):
    assert outcome(quote) == reason


LEGEND = "only a legend, or a mark without its row"
BOTH = "a mark beside a star, a dagger or a p below a bound"
OTHER = "a test of something else"


# B4a

@pytest.mark.parametrize("quote", [
    "ns", "NS", "(ns)", "n.s.", "Not significant.", "not significant", "nonsignificant", "a Not significant.",
    "ns = not significant", "ns: not significant", "NS, not significant", "n.s. = non-significant",
    "Not significant (ns)", "not significant = ns", "Note. ns = not significant.", "ns = p > .05", "NS: P > 0.05",
    "latency 12 ns", "latency 12ns", "pain 41.2 39.0 ns", "pain 41.2 39.0 NS", "ns = nanoseconds", "NS-398 group",
    "pain 41.2 39.0 0.01 a Not significant.", "pain 41.2 39.0\na Not significant.", "pain 41.2 39.0\nNot significant.",
])
def test_not_a_mark(quote):
    assert outcome(quote) in (LEGEND, "test not readable")


def test_a_legend_alone_is_counted_as_one():
    assert {outcome(q) for q in ("ns = not significant", "Not significant.", "a Not significant.",
                                    "a p > .05", "* P > 0.05.", "\u2020p \u2265 .05")} == {LEGEND}


def test_a_legend_does_not_hide_the_result_beside_it():
    assert outcome("OR 1.19, 95% CI 0.84-1.69; ns = not significant") == "flag"


# B4b

@pytest.mark.parametrize("quote", [
    "night work 41.2% ns 33.1% **", "pain ns, sleep *", "pain ns, sleep \u2217", "pain ns, sleep \u2020",
    "pain ns, sleep \u2021", "pain ns, sleep p < .01", "pain ns, sleep P<0.01", "pain not significant, sleep p-value < .01",
])
def test_both_kinds_of_mark(quote):
    assert outcome(quote) == BOTH


# B4c

@pytest.mark.parametrize("word", [
    "heterogeneity", "interaction", "Interactions", "I2 = 12%,", "I\u00b2 = 12%,", "Hosmer", "Lemeshow", "Shapiro",
    "Kolmogorov", "Levene", "normality", "goodness", "goodness-of-fit", "fit", "baseline", "homogeneity", "trend"])
def test_someone_elses_test(word):
    assert outcome(f"{word} p = .31") == OTHER and outcome(f"{word} test ns") == OTHER


def test_the_other_test_words_match_whole():
    assert outcome("benefits p = .31") == "flag" and outcome("fitness p = .31") == "flag"


def test_the_row_label_can_name_another_test():
    c = claim("p = .31", label="Test for heterogeneity")
    assert judge(Pair(A, c, c), S) == (None, OTHER)


# a table whose statistics are named only in its header row

@pytest.mark.parametrize("quote", [
    "OR lower upper p\nnight work 1.19 0.84 1.69 0.33", "OR | lower | upper | p | night work | 1.19 | 0.84 | 1.69 | 0.33",
    "Exposure n OR Lower Upper P\nnight work 120 1.19 0.84 1.69 0.33",
    "Outcome Odds ratio Lower 95% CI Upper 95% CI P value\nback pain 1.19 0.84 1.69 .33",
    "Outcome aOR 95% CI lower 95% CI upper p-value\nback pain 1.19 0.84 1.69 0.330",
    "HR lower limit upper limit p back pain 1.19 0.84 1.69 0.33", "RR (95% CI: lower, upper) p\nback pain 1.19 0.84 1.69 0.33",
])
def test_header_row_and_data_row(quote):
    assert outcome(quote) == "flag"


@pytest.mark.parametrize("quote,reason", [
    ("night work 1.19 0.84 1.69 0.33", "test not readable"),                         # no header, no reading
    ("OR lower upper p", "test not readable"),
    ("OR lower upper p\nnight work 1.39 1.04 1.69 0.012", SHOWS), ("OR lower upper p\nnight work 1.39 1.04 1.69 <0.001", SHOWS),
    ("OR lower upper p\nnight work 1.30 1.00 1.69 0.05", SHOWS),
    ("OR lower upper p\nnight work 1.19 0.84 1.69 0.012", "interval and its own p disagree"),
    ("OR lower upper p\nnight work 1.19 0.84 1.69 .05", "interval and its own p disagree"),
    ("OR lower upper p\nnight work 1.19 0.84 1.69 < 0.05", "interval and its own p disagree"),
    ("OR lower upper p\nnight work 1.19 0.84 1.69", "test not readable"),
    ("OR lower upper p\nnight work 1.19 0.84 1.69 0.33*", "test not readable"),
    ("OR lower upper p\nnight work 1.19 1.24 1.69 0.33", "test not readable"),
    ("OR lower upper p\nnight work 1.19 1.69 0.84 0.33", "test not readable"),
    ("OR lower upper p\nnight work 1.19 0.84 1.69 0.33 1.39", "test not readable"),
    ("OR lower upper p\nnight work 1.19 0.84 1.69 1.33", "test not readable"),
    ("OR lower upper p n\nnight work 1.19 0.84 1.69 0.33", "test not readable"),
    ("OR lower upper p\nnight work 1.39 1.04 1.69 0.012 tea 1.19 0.84 1.69 0.33", "test not readable"),
    ("OR lower 90% CI upper 90% CI p\nnight work 1.19 0.84 1.69 0.33", "test not readable"),
    ("crude OR adjusted OR lower upper p\nnight work 1.39 1.19 0.84 1.69 0.33", "test not readable"),
    ("beta lower upper p\nnight work 1.19 0.84 1.69 0.33", "test not readable"),
    ("log OR lower upper p\nnight work 1.19 0.84 1.69 0.33", "test not readable"),
    ("Interaction OR lower upper p\nnight work 1.19 0.84 1.69 0.33", OTHER),
])
def test_header_row_not_a_flag(quote, reason):
    assert outcome(quote) == reason


# B3a

ROW = "back pain 41.2 39.0 OR 1.19, 95% CI 0.84-1.69"


def test_quotes_of_different_length_pair_and_the_shorter_decides():
    short = "OR 1.19, 95% CI 0.84-1.69"
    for a, b in ((ROW, short), (short, ROW)):
        (pair,), counted = pair_readings([claim(a)], [claim(b)])
        assert not counted
        assert decide_pair(pair, S)["test_quote"] == short
    # A result in the longer quote that shows an effect stops the flag: an adjusted result, or the paper's own p.
    (pair,), _ = pair_readings([claim(short + "; aOR 1.39, 95% CI 1.04-1.69")], [claim(short)])
    assert decide_pair(pair, S) is None
    (pair,), _ = pair_readings([claim("OR 1.39, 95% CI 0.99-1.96, p = .04")], [claim("OR 1.39, 95% CI 0.99-1.96")])
    assert decide_pair(pair, S) is None


@pytest.mark.parametrize("short,long,n", [
    ("t = 1.02, p = .31", "pain 41.2 t = 1.02, p = .31", 1),
    ("p = .31", "t = 1.02, p = .31", 0),                                 # one number and no mark
    ("t = 1.02, ns", "pain 41.2 39.0 t = 1.02, ns", 1),                 # one number and a mark
    ("pain 12 ns", "pain 11 12 ns", 0),                                 # nanoseconds are not a mark
    ("41.2 .31", "pain 41.2 39.0 p = .31", 0), ("39.0 41.2", "pain 41.2 39.0 p = .31", 0),   # not a run, not in order
    ("pain ns", "pain 41.2% 39.0% ns", 0),                              # B3: no number, so only with the same quote
])
def test_which_short_quotes_pair(short, long, n):
    assert pairs([claim(short)], [claim(long)])[0] == pairs([claim(long)], [claim(short)])[0] == n


# B3b

@pytest.mark.parametrize("other", [A[:-1], A + " ", A[:-1] + " .", A[:-1] + "\n", "Results: " + A])
def test_a_final_full_stop_does_not_part_the_sentence(other):
    assert pairs([claim("p = .31")], [claim("p = .31", other)]) == (1, {})


# B1a

def test_the_row_labels_must_be_the_same():
    def two(a, b):
        return pairs([claim("p = .31", label=a)], [claim("p = .31", label=b)])
    assert two("back pain", "back \u00a0pain") == (1, {}) == two("", " ") == two("", None)
    different = (0, {"the two readings give different row labels": 1})
    assert two("back pain", "dry skin") == different == two("back pain", "")


def test_both_quotes_of_the_pair_must_show_no_effect():
    assert outcome("pain 41.2% 39.0% ns", "pain 41.2% 39.0%") == "test not readable"
    assert outcome("p < .31", "p = .31") == SHOWS


def test_what_a_flag_holds():
    flag = decide_pair(Pair(A, claim("p = .31", label="back pain"), claim("P = .31")), S)
    assert flag["sentence"] == A and flag["test_quote"] == "p = .31" and flag["where"] == "Table 2"
    assert flag["row_label"] == "back pain"
    assert flag["says"] == SAYS == ("The sentence states an effect; the paper's own test of it, quoted here, "
                                    "does not show one at the .05 level.")


# B4e, added after a known-answer run: both readings handed over sentences that
# themselves said the result was not significant, and code flagged them.
@pytest.mark.parametrize("sentence, flagged", [
    ("Tea drinking was associated with tooth decay.", True),
    ("People with tea drinking were more likely to have tooth decay than people without it.", True),
    ("There was no association between daily tea drinking and tooth decay.", False),
    ("The groups differed in tooth decay, but the difference was not significant.", False),
    ("Tooth decay was higher with tea drinking, without a significant difference.", False),
])
def test_a_sentence_that_itself_denies_the_effect_is_never_flagged(sentence, flagged):
    from claim_check.linking import default_settings
    from claim_check.pairs import CAUTIOUS, Pair, judge
    s = default_settings()
    claim = {"sentence": sentence, "row_label": "tooth decay", "test_where": "Table 2",
             "test_quote": "tooth decay OR 0.89 (95% CI 0.67 to 1.19), p = 0.44"}
    flag, reason = judge(Pair(sentence, dict(claim), dict(claim)), s)
    assert (flag is not None) == flagged
    if not flagged:
        assert reason == CAUTIOUS


def test_b4k_a_result_that_shows_no_effect_beside_a_star_is_not_flagged():
    from claim_check.linking import default_settings
    from claim_check.pairs import BOTH_MARKS, Pair, judge
    s = default_settings()
    sentence = "Tea drinking was associated with tooth decay."

    def claim(quote):
        return {"sentence": sentence, "outcome": "tooth decay", "row_label": "tooth decay", "test_where": "Table 2",
                "test_quote": quote}
    plain, starred = "tooth decay OR 1.19, 95% CI 0.84-1.69", "tooth decay OR 1.19, 95% CI 0.84-1.69 **"
    assert judge(Pair(sentence, claim(plain), claim(plain)), s)[0] is not None
    assert judge(Pair(sentence, claim(starred), claim(starred)), s) == (None, BOTH_MARKS)
