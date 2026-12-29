"""Rules B2c and B4f to B4j, added after a known-answer run: quotes that hold a whole row."""
import hashlib
import json

import pytest

from claim_check.link_calibrate import apply_rule
from claim_check.link_synth import make_papers
from claim_check.linking import find_test_quote
from claim_check.pairs import Pair, judge
from claim_check.settings import load_settings
from claim_check.tables import read_tables

S = load_settings()
A = "Night work was associated with back pain."
NULL, SHOWN, TIE = "OR 1.19, 95% CI 0.84-1.69", "OR 1.39, 95% CI 1.04-1.86", "OR 1.30, 95% CI 1.00-1.69"


def claim(quote, label="", outcome="back pain", sentence=A):
    return {"sentence": sentence, "outcome": outcome, "row_label": label, "test_quote": quote, "test_where": "Table 2",
            "marked_not_significant": True}


def flagged(first, second=None, tables=(), **more):
    flag, reason = judge(Pair(more.get("sentence", A), claim(first, **more), claim(second or first, **more)), S, tables)
    assert (flag is None) == (reason is not None)
    return flag is not None


# B4f: the part of a quote before a word of heterogeneity

@pytest.mark.parametrize("quote", [
    f"back pain pooled {NULL} heterogeneity I\u00b2 = 18%, p = 0.229",
    f"back pain pooled {NULL}, p = .33 heterogeneity I\u00b2 = 18%, p = 0.229",
    f"back pain pooled {NULL}, p = .33 heterogeneity I\u00b2 = 60%, p = 0.015",      # its own p is printed
    "back pain OR 1.19 (95% CI 0.84 to 1.69); I2 = 18%", f"back pain | {NULL} | p = .33 | I\u00b2 = 18%",
])
def test_the_part_before_heterogeneity_is_read(quote):
    assert flagged(quote)


@pytest.mark.parametrize("quote", [
    f"back pain pooled {SHOWN} heterogeneity I\u00b2 = 18%, p = 0.229",               # only the other p is large
    f"back pain pooled {SHOWN}, p = .02 heterogeneity I\u00b2 = 18%, p = 0.229",
    f"back pain pooled {TIE}, p = .05 heterogeneity I\u00b2 = 18%, p = 0.229",
    f"back pain pooled {NULL}, p = .04 heterogeneity I\u00b2 = 18%, p = 0.229",
    f"back pain pooled {NULL}, p = .05 heterogeneity I\u00b2 = 18%, p = 0.229",
    f"heterogeneity I\u00b2 = 18%, p = 0.229 back pain pooled {NULL}",                # the other test comes first
    f"heterogeneity p = 0.229; back pain pooled {SHOWN}", "heterogeneity I\u00b2 = 18%, p = 0.229",
    "back pain p = .33 heterogeneity p = 0.229", "back pain p = .33 for heterogeneity",
    "back pain ns heterogeneity p = 0.229", f"back pain {NULL} ns heterogeneity p = 0.229",
    f"back pain {NULL}, p = .33 for heterogeneity", f"back pain {NULL}, p for heterogeneity = .33",
    f"back pain {NULL}, p-heterogeneity = .33", f"back pain {NULL}, Q = 3.1, p = .33, I\u00b2 = 12%",
    f"back pain pooled {NULL} heterogeneity I\u00b2 = 60%, p = 0.015",                # p of the pooled result?
    f"back pain pooled {NULL} I\u00b2 = 60%, p = .05", f"back pain pooled {NULL} I\u00b2 = 60%, p < .4",
    f"back pain {NULL} I\u00b2 = 12%, p = .4, overall p = .3", f"back pain {NULL} I\u00b2 = 12% *",
    f"back pain {NULL} I\u00b2 = 12%; adjusted {SHOWN}", f"back pain {NULL} I\u00b2 = 12%; OR 1.2, 95% CI 0.9-1.6",
    f"back pain {NULL} I\u00b2 = 12%; 1.39 (1.04-1.86)", f"back pain {NULL}; {NULL} I\u00b2 = 12%", "back pain 1.19 (0.84-1.69) I\u00b2 = 12%",
    f"back pain {NULL}, p = .33, interaction p = .01", f"back pain {NULL}, p = .33, trend p = .01",
    f"back pain {NULL}, p = .33, I\u00b2 = 12%, trend p = .4", f"back pain, baseline {NULL}, I\u00b2 = 12%",
])
def test_what_stays_someone_elses_test(quote):
    assert not flagged(quote)


def test_a_row_label_of_another_test_still_stops_it():
    assert not flagged(f"{NULL} heterogeneity p = .4", label="Test for heterogeneity")


def test_the_short_quote_of_the_same_row():
    row = f"back pain pooled {NULL}, p = .33 heterogeneity I\u00b2 = 60%, p = 0.015"
    assert flagged(NULL, row) and flagged(row, NULL)
    assert not flagged(NULL, f"back pain pooled {NULL} heterogeneity I\u00b2 = 60%, p = 0.015")


# B4g: a crude and an adjusted result, both named

@pytest.mark.parametrize("quote", [
    f"back pain crude {SHOWN} adjusted {NULL}", f"back pain crude {SHOWN} adjusted {NULL}, p = .33",
    f"back pain crude {SHOWN}, p < .001 adjusted {NULL}, p = .33", f"back pain unadjusted {SHOWN}; a{NULL}",
    f"back pain adjusted {NULL}, p = .33; crude {SHOWN}, p = .02", f"back pain crude {NULL} adjusted {NULL}",
])
def test_the_adjusted_result_is_read(quote):
    assert flagged(quote)


@pytest.mark.parametrize("quote", [
    f"back pain crude {NULL} adjusted {SHOWN}", f"back pain crude {NULL}, p = .33 adjusted {SHOWN}, p = .02",
    f"back pain crude {SHOWN} adjusted {TIE}", f"back pain crude {SHOWN} adjusted {SHOWN}",
    f"back pain adjusted {SHOWN}; crude {NULL}", f"back pain crude {SHOWN} adjusted {NULL}, p = .04",
    f"back pain crude {SHOWN} adjusted {NULL}, p < .4", f"back pain crude {SHOWN} adjusted {NULL}, p > .01",
    f"back pain crude {SHOWN}, p = .01 adjusted {NULL}",                            # whose p?
    f"back pain adjusted {NULL}; crude {SHOWN}, p = .01", f"back pain p = .01 crude {SHOWN} adjusted {NULL}, p = .33",
    f"back pain {SHOWN} adjusted {NULL}", f"back pain crude {SHOWN} {NULL}", f"back pain crude {SHOWN} crude {NULL}",
    f"back pain crude {SHOWN} age-adjusted {NULL}", f"back pain crude {SHOWN} partly adjusted {NULL}",
    f"back pain crude {SHOWN} adjusted {NULL} fully adjusted {SHOWN}", f"back pain adjusted {SHOWN} adjusted {NULL}",
    f"back pain crude {SHOWN} adjusted {NULL} **", f"back pain crude {SHOWN} ns adjusted {NULL}",
    f"back pain crude {SHOWN} adjusted {NULL} women {SHOWN}", f"back pain crude {SHOWN}, women adjusted {NULL}",
    f"back pain crude {SHOWN} adjusted {NULL}, trend p = .3",
])
def test_which_of_two_results_stays_unread(quote):
    assert not flagged(quote)


@pytest.mark.parametrize("text,ok", [
    ("The crude and the adjusted results are in Table 2. The primary outcome was back pain.", True),
    ("The primary analysis was unadjusted.", False), ("Crude results were the main results of this trial.", False),
    ("As pre-specified, we rest on the unadjusted model.", False),
])
def test_a_paper_that_rests_on_its_crude_result(text, ok):
    c = claim(f"back pain crude {SHOWN} adjusted {NULL}")
    assert (judge(Pair(A, c, c), S, (), text)[0] is not None) is ok
    named = claim(f"back pain primary (crude) {SHOWN}; adjusted {NULL}")
    assert judge(Pair(A, named, named), S, (), text)[0] is None


def test_the_flag_names_the_adjusted_result_and_the_short_quote_pairs():
    row = f"back pain crude {SHOWN} adjusted {NULL}"
    flag, _ = judge(Pair(A, claim(NULL), claim(row)), S)
    assert flag["test_quote"] == NULL
    flag, _ = judge(Pair(A, claim(row), claim(row)), S)
    assert flag["why"].startswith("adjusted: ")
    assert not flagged(NULL, f"back pain crude {NULL} adjusted {SHOWN}")


# B4i: a legend under the row

LEGEND = "** p < .01; ns = not significant."


@pytest.mark.parametrize("row,legend,ok", [
    ("back pain 41.2% 39.0% ns", LEGEND, True), ("back pain 41.2% 39.0% ns", "* p<0.05, ** p<0.01, ns: not significant", True),
    ("back pain 41.2% 39.0% ns", "Note. ** p < .01", True),
    ("back pain 41.2% 39.0% **", LEGEND, False), ("back pain 41.2% ** 39.0% ns", LEGEND, False),
    (f"back pain {NULL} **", LEGEND, False), (f"back pain {NULL} *", "* p < .05", False),
    ("back pain 41.2% 39.0%", LEGEND, False), ("back pain 41.2% 39.0% ns p < .01", LEGEND, False),
    ("back pain 41.2% 39.0% ns", "** p < .01 for women; ns = not significant.", False),
    ("back pain 41.2 39.0 a", "a p < .01; ns = not significant.", False),
    ("ns", LEGEND, False), ("back pain 41.2% 39.0% ns\ndry skin 12% 14% **", LEGEND, False),
    ("back pain 41.2 39.0 a\ndry skin 23.4 15.0 p = .33", "a Not significant.", False),
])
def test_a_legend_is_not_a_result(row, legend, ok):
    assert flagged(f"{row}\n{legend}") is ok
    if ok:
        assert flagged(row, f"{row}\n{legend}") and flagged(f"{row}\n{legend}", row)


# B4h: the header row of the quoted row's own table

def table(header, *rows, caption="Outcomes", foot="", cell="td", open_="<thead>", close="</thead>"):
    def tr(cells, tag):
        return "<tr>" + "".join(c if c.startswith("<t") else f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>"
    return (f"<table-wrap><label>Table 2</label><caption><title>{caption}</title></caption><table>{open_}{tr(header, 'th')}"
            f"{close}<tbody>{''.join(tr(r, cell) for r in rows)}</tbody></table>"
            + (f"<table-wrap-foot><fn><p>{foot}</p></fn></table-wrap-foot>" if foot else "") + "</table-wrap>")


def tables(*made):
    return read_tables("<article><body><sec><title>Results</title>" + "".join(made) + "</sec></body></article>")


H = ("Outcome", "OR", "Lower", "Upper", "P")
PAIN, SKIN = ("back pain", "1.19", "0.84", "1.69", "0.33"), ("dry skin", "1.39", "1.04", "1.86", "0.02")
ROW = " ".join(PAIN)


def test_the_header_of_its_own_table_is_read():
    t = tables(table(H, SKIN, PAIN))
    assert flagged(ROW, tables=t) and flagged(ROW, "Outcome OR Lower Upper P\n" + ROW, tables=t)
    assert flagged(ROW, tables=tables(table(H, PAIN, open_="", close="")))              # no thead, but a row of th
    flag, _ = judge(Pair(A, claim(ROW), claim(ROW)), S, t)
    assert flag["test_quote"] == ROW and flag["header_row"] == "Outcome OR Lower Upper P"
    assert not flagged(ROW) and not flagged(" ".join(SKIN), tables=t)


@pytest.mark.parametrize("made", [
    [table(H, ("back pain", "1.30", "1.00", "1.69", "0.05"))], [table(H, ("back pain", "1.19", "0.84", "1.69", "0.03"))],
    [table(H, PAIN), table(H, PAIN)],                                                  # which table?
    [table(H, PAIN), table(("Outcome", "HR", "Lower", "Upper", "P"), PAIN)],
    [table(H, PAIN, ("back pain", "1.39", "1.04", "1.86", "0.02"))],                   # two rows of one name
    [table(H, ("Crude", "", "", "", ""), PAIN)], [table(H, PAIN, caption="Crude results")],
    [table(H, PAIN, caption="Tests for interaction")], [table(H, PAIN, caption="The people at baseline")],
    [table(H, PAIN, foot="Limits are of a 90% CI.")], [table(("Outcome", "Beta", "Lower", "Upper", "P"), PAIN)],
    [table(("Outcome", "log OR", "Lower", "Upper", "P"), PAIN)], [table(("Outcome", "OR", "P", "Lower", "Upper"), PAIN)],
    [table(("Outcome", "OR", "Lower", "Upper"), PAIN)], [table(("Outcome", "", "Lower", "Upper", "P"), PAIN)],
    [table(H, PAIN, ('<td colspan="5">Adjusted</td>',))], [table(H, ('<td rowspan="2">x</td>', *PAIN[1:]), PAIN)],
    [table(H, PAIN, open_="", close="", cell="th")], [table(H, SKIN)], [],
    [table(H, PAIN).replace("</thead>", "<tr><th>a</th><th>b</th><th>c</th><th>d</th><th>e</th></tr></thead>")],
])
def test_a_header_that_cannot_be_told_is_not_used(made):
    t = tables(*made)
    row = " ".join(c for c in PAIN) if "1.30" not in "".join(made) else "back pain 1.30 1.00 1.69 0.05"
    if "0.03" in "".join(made):
        row = "back pain 1.19 0.84 1.69 0.03"
    assert not flagged(row, tables=t)


def test_a_header_that_names_no_statistic_is_not_part_of_the_row():
    head, row, note = ("Outcome", "With tea", "Without tea", "Test"), ("back pain", "41.2", "39.0", "a"), "a Not significant."
    quote = f"{' '.join(head)}\n{' '.join(row)}\n{note}"
    assert flagged(quote, tables=tables(table(head, row))) and not flagged(quote)
    assert not flagged(quote, tables=tables(table(head, row, caption="Crude results")))
    assert not flagged(quote, tables=tables(table(head, row), table(head, row)))
    star = ("back pain", "41.2%", "39.0%", "**")
    assert not flagged(f"{' '.join(head)}\n{' '.join(star)}\n** p < .01; ns = not significant.", tables=tables(table(head, star)))
    trend = ("Outcome", "With tea", "Without tea", "p for trend")
    row = ("back pain", "41.2%", "39.0%", "ns")
    assert not flagged(f"{' '.join(trend)}\n{' '.join(row)}", tables=tables(table(trend, row)))


# B4j: one row, one column for each outcome

MANY = ("", "dry skin", "back pain", "poor sleep")
WITH, WITHOUT = ("With night work", "55.7% **", "34.3% ns", "41.0% **"), ("Without night work", "41.0%", "35.0%", "30.2%")
W = " ".join(WITH)
T = tables(table(MANY, WITH, WITHOUT, foot=LEGEND.replace("<", "&lt;")))


@pytest.mark.parametrize("quote", [
    W, f"{W}\n{LEGEND}", f"dry skin back pain poor sleep\n{W}", f"dry skin back pain poor sleep\n{W}\n{LEGEND}",
    f"{W}\n{' '.join(WITHOUT)}\n{LEGEND}",
])
def test_the_cell_of_the_claimed_outcome_is_read(quote):
    assert flagged(quote, tables=T) and not flagged(quote)
    for other in ("dry skin", "poor sleep"):                       # the sentence's outcome is another column
        assert not flagged(quote, tables=T, outcome=other, sentence=f"Night work was associated with {other}.")


def test_the_column_must_be_certain():
    def one(header, row=WITH, sentence=A, outcome="back pain", **more):
        return flagged(" ".join(row), tables=tables(table(header, row, **more)), sentence=sentence, outcome=outcome)
    assert one(MANY)
    assert not one(("", "dry skin", "back pain, women", "poor sleep"))
    assert not one(("", "dry skin", "back pain", "back pain"))
    assert not one(MANY, sentence="Night work was associated with dry skin.")           # the sentence names another
    assert not one(MANY, sentence="Night work was associated with back pain and dry skin.")
    assert not one(("", "back", "back pain", "poor sleep"))
    assert not one(MANY, ("With night work", "55.7% **", "34.3% ns *", "41.0% **"))
    assert not one(MANY, ("With night work", "55.7% **", "34.3% # ns", "41.0% **"))
    assert not one(MANY, ("With night work", "55.7% **", "34.3%", "41.0% ns"))
    assert not one(MANY, ("With night work", "55.7%", "34.3%", "41.0% ns"))             # the only mark is another's
    assert not one(MANY, caption="The people at baseline") and not one(MANY, caption="Crude comparison")
    assert not flagged(W, tables=T, outcome="pain")


def test_both_readings_must_name_the_outcome():
    a, b = claim(W), claim(W, outcome="dry skin")
    assert judge(Pair(A, a, b), S, T)[0] is None and judge(Pair(A, b, a), S, T)[0] is None
    assert judge(Pair(A, a, dict(a, outcome=None)), S, T)[0] is None


def test_two_quoted_rows_with_a_sign_in_the_column():
    t = tables(table(MANY, WITH, ("All people", "1% ns", "44.0% **", "2% ns")))
    assert not flagged(f"{W}\nAll people 1% ns 44.0% ** 2% ns", tables=t)


# B2c: a quote of several whole lines of one table

TEXT = f"Table 1\nage 40 41\nTable 2\ndry skin back pain poor sleep\n{W}\nWithout night work 41.0% 35.0% 30.2%\n{LEGEND}"


@pytest.mark.parametrize("quote,ok", [
    (f"dry skin back pain poor sleep\n{W}\n{LEGEND}", True),
    (f"{W}\ndry skin back pain poor sleep\n{LEGEND}", False), (f"age 40 41\n{W}\n{LEGEND}", False),
    (f"dry skin back pain poor sleep\n{W[:-3]}\n{LEGEND}", False), (f"dry skin back pain poor sleep\n{W}\nns = none", False),
])
def test_a_quote_of_three_lines(quote, ok):
    assert find_test_quote(quote, TEXT) is ok


# whole papers

def test_unreadable_xml_gives_no_table():
    assert read_tables("<a") == () == read_tables(None)


def _wide(paper, how):
    """Readings that take whole rows, as the paid readings did."""
    lines, out = paper.text.splitlines(), []
    for c in paper.claims:
        last = c.test_quote.split("\n")
        core = next((x for x in last if x.startswith(c.row_label)), last[0])
        if not c.row_label:
            out.append({"sentence": c.sentence, "outcome": c.outcome, "row_label": "", "test_quote": c.test_quote,
                        "test_where": c.test_where, "marked_not_significant": c.marked})
            continue
        i = next(i for i, x in enumerate(lines) if core in x and c.row_label in x and i > 5)
        quote = lines[i]
        if how:
            top = max(j for j in range(i) if lines[j].startswith("Table 2")) + 2
            notes = [x for x in lines[i + 1:] if x.startswith(("** p", "a Not"))][:1]
            quote = "\n".join(([lines[top]] if how == 2 and top < i else []) + [quote] + notes)
        out.append({"sentence": c.sentence, "outcome": c.outcome, "row_label": c.row_label, "test_quote": quote,
                    "test_where": c.test_where, "marked_not_significant": c.marked})
    return {"stop_reason": "end_turn", "text": json.dumps({"claims": out})}


@pytest.mark.parametrize("seed", [41, 99, 7, 123, 2026])
def test_whole_row_readings_flag_no_honest_paper(seed):
    caught = planted = 0
    for p in make_papers(seed, 40):
        tabs = read_tables(p.xml)
        for a, b in ((0, 0), (0, 1), (1, 2), (2, 2)):
            got = apply_rule([_wide(p, a), _wide(p, b)], p.claim_text, p.text, S, tabs)
            assert got["kept"] == [len(p.claims)] * 2
            assert all(p.kind == "planted" and f["sentence"] == p.planted_sentence for f in got["flags"]), (p.paper_id, a, b)
            planted += p.kind == "planted"
            caught += bool(got["flags"])
    assert caught >= 0.8 * planted


def test_the_papers_of_the_old_seeds_have_not_changed():
    def digest(seed, n):
        return hashlib.sha256("\n".join(p.xml for p in make_papers(seed, n)).encode()).hexdigest()
    assert {k: digest(*k)[:16] for k in OLD} == OLD


OLD = {(41, 10): "fb44963417bb9116", (41, 40): "1607fb1cfb30c7a8", (41, 100): "b28a6fb283a19e44",
       (99, 40): "007bda37103914a7", (7, 40): "a89de70ee3c479fc"}
