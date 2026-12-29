import pytest

from lead_tools.schema import STEPS, number_in_quote, validate_lead
from tests.lead_tools.builders import lead

GONE = object()


def test_a_fully_valid_lead_has_no_problems():
    assert validate_lead(lead()) == []


def test_nullable_fields_may_be_null_and_status_empty():
    d = lead(main_claim=None, status={})
    d["paper"].update(pmcid=None, licence=None, citations=None, countries=[])
    d["claims"][0]["where"].update(row=None, column=None, pdf_page=None)
    assert validate_lead(d) == []


def _change(d, path, value):
    for key in path[:-1]:
        d = d[key]
    if value is GONE:
        del d[path[-1]]
    else:
        d[path[-1]] = value


def _name(path):
    out = ""
    for key in path:
        out += f"[{key}]" if isinstance(key, int) else (f".{key}" if out else key)
    return out


C = ("claims", 0)
W = C + ("where",)
I = C + ("inputs", "p")
S = ("status", "sources")
BAD = [
    (("schema",), [GONE, 2, "1", True]),
    (("id",), [GONE, "", "Upper", "a b", "a_b", 7]),
    (("paper",), [GONE, None, []]),
    (("paper", "doi"), [GONE, "11.1/x", None]),
    (("paper", "pmcid"), [GONE, "123", "PMC", 5]),
    (("paper", "licence"), [GONE, 3]),
    (("paper", "year"), [GONE, 1899, 2101, "2020", True]),
    (("paper", "journal"), [GONE, None]),
    (("paper", "citations"), [GONE, -1, 1.5, "3"]),
    (("paper", "countries"), [GONE, "US", [1]]),
    (("paper", "registered_trial"), [GONE, 0, "no"]),
    (("kind",), [GONE, "other", []]),
    (("source_scan",), [GONE, "", 3]),
    (("claims",), [GONE, [], {}]),
    (C, ["text"]),
    (W, [GONE, "Table 2"]),
    (W + ("section",), [GONE, "", None]),
    (W + ("row",), [GONE, 2]),
    (W + ("column",), [GONE, 2]),
    (W + ("pdf_page",), [GONE, 0, "3", True]),
    (C + ("quotes",), [GONE, [], "p = .016", ["ok", ""], [3]]),
    (C + ("rule",), [GONE, "", 3]),
    (C + ("inputs",), [GONE, [], None]),
    (I, [0.016]),
    (I + ("value",), [GONE, "0.016", True, None, float("nan"), float("inf")]),
    (I + ("quote",), [GONE, "1", 1.0, True]),
    (("main_claim",), [GONE, "text"]),
    (("main_claim", "where"), [GONE, "results", []]),
    (("main_claim", "quote"), [GONE, "", 3]),
    (("status",), [GONE, None, []]),
    (S, ["agree"]),
    (S + ("result",), [GONE, 1, ""]),
    (S + ("at",), [GONE, "yesterday", "2026-12-21", "2026-13-01T00:00:00", 5]),
    (S + ("by",), [GONE, "model", "owner"]),
]


@pytest.mark.parametrize("path,value", [(p, v) for p, values in BAD for v in values])
def test_missing_or_wrong_field_is_reported_by_name(path, value):
    d = lead()
    _change(d, path, value)
    problems = validate_lead(d)
    name = _name(path).replace("inputs.p", "inputs['p']").replace("status.sources", "status['sources']")
    assert any(name in p for p in problems), problems


def test_unknown_top_level_key_is_reported():
    assert any("surprise" in p for p in validate_lead(lead(surprise=1)))


def test_unknown_step_name_is_reported():
    d = lead(status={"guess": {"result": "x", "at": "2026-12-21T10:00:00", "by": "code"}})
    assert any("guess" in p for p in validate_lead(d))


@pytest.mark.parametrize("step", [s for s in STEPS if s != "owner_page_check"])
def test_code_steps_must_be_by_code(step):
    entry = {"result": "x", "at": "2026-12-21T10:00:00Z", "by": "code"}
    assert validate_lead(lead(status={step: entry})) == []
    assert any("by" in p for p in validate_lead(lead(status={step: dict(entry, by="owner")})))


def test_owner_page_check_must_be_by_owner():
    entry = {"result": "matches", "at": "2026-12-21T10:00:00Z", "by": "owner"}
    assert validate_lead(lead(status={"owner_page_check": entry})) == []
    problems = validate_lead(lead(status={"owner_page_check": dict(entry, by="code")}))
    assert any("owner_page_check" in p and "by" in p for p in problems)


def test_input_value_not_in_its_quote_is_a_problem():
    d = lead()
    d["claims"][0]["inputs"]["p"]["value"] = 0.16
    assert any("inputs['p']" in p and "quote" in p for p in validate_lead(d))


@pytest.mark.parametrize("index", [2, -1])
def test_input_quote_index_out_of_range_is_a_problem(index):
    d = lead()
    d["claims"][0]["inputs"]["p"]["quote"] = index
    assert any("inputs['p'].quote" in p for p in validate_lead(d))


@pytest.mark.parametrize("bad", [None, [], "x", 3, {}, {"claims": [None], "status": {1: 2}, 5: 6},
                                 {"claims": [{"quotes": None, "inputs": {"a": {"value": 10 ** 5000, "quote": 0}}}]}])
def test_bad_input_never_raises(bad):
    assert validate_lead(bad)


@pytest.mark.parametrize("value,quote", [
    (0.016, "p = .016"), (0.016, "p = 0.016"), (-1.13, "−1.13"), (-1.13, "–1.13"), (-1.13, "d = -1.13"),
    (-1.13, "− 1.13"), (2503, "2,503 acceptances"), (0.8, "SE 0.80"), (1.19, "AOR 1.19; 95% CI"),
    (1.69, "0.84–1.69"), (1.69, "0.84-1.69"), (1.69, "0.84 – 1.69"), (-0.5, "−2.0 to −0.5"), (5, "Fig.5"),
    (117, "F(2,117) = 3.10"), (2, "F (2,117) = 3.10"), (12, "n = 12."),
])
def test_number_in_quote_true(value, quote):
    assert number_in_quote(value, quote)


@pytest.mark.parametrize("value,quote", [
    (1.19, "11.19"), (1.19, "1.195"), (0.16, ".016"), (16, ".016"), (503, "2,503"), (2, "2,503"),
    (1.13, "−1.13"), (-1.13, "1.13"), (-1.69, "0.84–1.69"), (-19, "COVID-19"), (0.3, "section 1.2.3"),
    (1, "no digits"), (True, "1"), ("1", "1"), (1, None), (float("nan"), "nan"),
])
def test_number_in_quote_false(value, quote):
    assert not number_in_quote(value, quote)


def _found(**changes):
    return {"recompute": "stands", "why": "text", "innocent": "clean", "blocking": [], "would_fit_if": ["a"],
            "not_tried_by_code": [], **changes}


@pytest.mark.parametrize("entry", [
    _found(), _found(innocent="blocked", blocking=["b"]), _found(recompute="fits", innocent="not tried"),
    _found(recompute="cannot tell", innocent="not tried"),
])
def test_claim_results_are_optional_and_valid(entry):
    assert validate_lead(lead(claim_results=[entry])) == []


@pytest.mark.parametrize("results", [
    None, {}, [], [_found(), _found()], ["clean"], [{}], [_found(recompute="maybe")], [_found(recompute=[])],
    [_found(why="")], [_found(innocent="none found")], [_found(blocking="b")], [_found(would_fit_if=[""])],
    [_found(not_tried_by_code=[3])], [_found(innocent="blocked")], [_found(blocking=["b"])],
    [_found(innocent="not tried")], [_found(recompute="fits")],
])
def test_wrong_claim_results_are_reported(results):
    assert any("claim_results" in p for p in validate_lead(lead(claim_results=results)))
