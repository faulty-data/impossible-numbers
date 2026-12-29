import json

from balance_check.design_calibrate import against_paper, build_cases, score
from balance_check.design_reading import parse_design
from balance_check.run import SCHEMA, design_request
from balance_check.screen import BalanceDesign


def _perfect_reply(case):
    a = case.answer
    s = case.text.split("Methods\n", 1)[1]
    sent = next(x for x in s.split(". ") if "random" in x.lower() or "allocat" in x.lower()
                or "assigned" in x.lower() or "matched" in x.lower() or "chose" in x.lower())
    q = sent.rstrip(".")
    return json.dumps({"randomized": a.randomized, "randomized_quote": q if a.randomized is not None else "",
                       "unit": a.unit, "unit_quote": q if a.unit else "",
                       "allocation": a.allocation, "allocation_quote": q if a.allocation else "",
                       "stratified_on": list(a.stratified_on), "stratified_quote": q if a.stratified_on else ""})


def test_cases_are_reproducible_and_cover_both_kinds():
    c1, c2 = build_cases(7), build_cases(7)
    assert [c.text for c in c1] == [c.text for c in c2]
    assert any(c.answer.randomized is True for c in c1) and any(c.answer.randomized is not True for c in c1)


def test_against_paper_names_each_widening_error():
    ans = BalanceDesign(True, "cluster", "stratified", ("site",))
    assert against_paper(BalanceDesign(True, "individual", "simple"), ans) == [
        "cluster read as individual", "stratified read as simple"]
    assert against_paper(BalanceDesign(True), BalanceDesign(None)) == ["read as randomized"]
    assert against_paper(BalanceDesign(), ans) == []


def test_a_reading_never_wider_than_the_answer_passes():
    pairs = []
    for c in build_cases(3, 1):
        d, _ = parse_design(_perfect_reply(c), c.text, list(c.answer.stratified_on))
        pairs.append((c, d))
    s = score(pairs)
    assert s["passed"], s["against_the_paper"]


def test_request_uses_the_pinned_prompt_and_schema():
    req = design_request("Methods. Participants were randomized.")
    assert req.schema is SCHEMA and req.model == "claude-haiku-5-5"
    assert "<paper>" in req.content[0].text


def test_design_schema_puts_no_enum_beside_a_type_list():
    """The API refuses an enum next to a list of types (400), so nullable choices use anyOf."""
    from balance_check.run import SCHEMA

    def walk(node):
        if isinstance(node, dict):
            assert not ("enum" in node and isinstance(node.get("type"), list)), node
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(SCHEMA)
    unit = SCHEMA["properties"]["unit"]
    assert {"type": "null"} in unit["anyOf"]
    assert set(unit["anyOf"][0]["enum"]) == {"individual", "cluster", "crossover"}
