# tests/reading/test_reply.py
import copy, json
from dataclasses import fields
import pytest
from table_check.model import Role, TableNotes
from table_check.reading.reply import REPLY_SCHEMA, InvalidReply, parse_reply, reply_to_table, table_to_reply
from table_check.synth.generate import generate_suite
from table_check.synth.honest import generate_honest
TABLES = [s.table for s in generate_suite(seed=7, n_tables=28) + generate_honest(seed=5, per_variant=1)]
BANNED = ("fraud", "fabricat", "misconduct", "manipulat", "intent", "dishonest", "falsif")
def conforms(schema, value):
    if "anyOf" in schema:
        return any(conforms(s, value) for s in schema["anyOf"])
    t = schema["type"]
    if t == "null": return value is None
    if t == "object":
        return (isinstance(value, dict) and set(value) == set(schema["properties"])
                and all(conforms(schema["properties"][k], v) for k, v in value.items()))
    if t == "array": return isinstance(value, list) and all(conforms(schema["items"], v) for v in value)
    if t == "string": ok = isinstance(value, str)
    elif t == "integer": ok = isinstance(value, int) and not isinstance(value, bool)
    elif t == "number": ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif t == "boolean": ok = isinstance(value, bool)
    else: return False
    return ok and ("enum" not in schema or value in schema["enum"])
def walk(s):
    yield s
    for v in s.values():
        if isinstance(v, dict): yield from walk(v)
        if isinstance(v, list): yield from (x for i in v if isinstance(i, dict) for x in walk(i))
def test_schema_is_closed_and_plain():
    for s in walk(REPLY_SCHEMA):
        if s.get("type") == "object":
            assert s["additionalProperties"] is False and s["required"] == list(s["properties"])
        assert not set(s) & {"minimum", "maximum", "minLength", "maxLength", "pattern", "multipleOf", "minItems"}
    assert list(REPLY_SCHEMA["properties"]["notes"]["properties"]) == [f.name for f in fields(TableNotes)]
    roles = REPLY_SCHEMA["properties"]["cells"]["items"]["properties"]["role"]["enum"]
    assert roles == [r.value for r in Role]
    text = json.dumps(REPLY_SCHEMA).lower()
    assert not any(b in text for b in BANNED)
def test_round_trip_every_generated_table():
    for t in TABLES:
        d = table_to_reply(t)
        assert conforms(REPLY_SCHEMA, d), t.table_id
        assert reply_to_table(d, t.paper_id, t.table_id) == t, t.table_id
        assert parse_reply(json.dumps(d, ensure_ascii=False), t.paper_id, t.table_id) == t
def test_ids_come_from_the_pipeline():
    t = TABLES[0]
    got = reply_to_table(table_to_reply(t), "synthetic", "S999")
    assert (got.paper_id, got.table_id) == ("synthetic", "S999")
def test_printed_strings_kept_exactly():
    d = table_to_reply(TABLES[0])
    d["cells"][0]["printed"] = " −1.489*** "
    assert reply_to_table(d, "p", "t").cells[0].raw == " −1.489*** "
def _with(change):
    d = table_to_reply(next(t for t in TABLES if t.kind == "regression"))
    change(d)
    return json.dumps(d)
@pytest.mark.parametrize("text", [
    "not json",
    "[]",
    '{"kind": "regression"}',
    _with(lambda d: d.update(extra=1)),
    _with(lambda d: d["notes"].pop("tails")),
    _with(lambda d: d["cells"][0].update(role="beta")),
    _with(lambda d: d["notes"].update(tails=3)),
    _with(lambda d: d["notes"]["star_legend"].append(copy.deepcopy(d["notes"]["star_legend"][0]))),
    _with(lambda d: d["notes"].update(quote="")),
    _with(lambda d: d["notes"].update(n=1.5)),
    _with(lambda d: d["notes"].update(n=True)),
    '{"kind": NaN}',
])
def test_invalid_replies(text):
    with pytest.raises(InvalidReply):
        parse_reply(text, "synthetic", "S000")
@pytest.mark.parametrize("text", [None, 3, b"{}", ["{}"]])
def test_reply_that_is_not_a_string(text):
    with pytest.raises(InvalidReply):
        parse_reply(text, "synthetic", "S000")


def _reg():
    return table_to_reply(next(t for t in TABLES if t.kind == "regression" and t.notes.star_legend))


def test_sources_in_the_schema():
    s = REPLY_SCHEMA["properties"]["sources"]["items"]
    assert list(s["properties"]) == ["field", "where", "words"]
    assert s["properties"]["field"]["enum"] == [f.name for f in fields(TableNotes) if f.name != "quote"]
    assert s["properties"]["where"]["enum"] == ["table", "paper"]


def test_parse_reply_full_returns_the_sources():
    from table_check.reading.reply import Source, parse_reply_full
    d = _reg()
    d["sources"][0]["where"] = "paper"
    table, sources = parse_reply_full(json.dumps(d, ensure_ascii=False), "p", "t")
    assert table == parse_reply(json.dumps(d, ensure_ascii=False), "p", "t")
    assert sources[0] == Source(d["sources"][0]["field"], "paper", d["sources"][0]["words"])
    assert {s.field for s in sources} == {x["field"] for x in d["sources"]}


def test_sources_required_for_each_stated_field():
    d = _reg()
    d["sources"] = [s for s in d["sources"] if s["field"] != "star_legend"]
    with pytest.raises(InvalidReply, match="without a source"):
        parse_reply(json.dumps(d), "p", "t")


def _twice(d, where):
    d["sources"].append({**d["sources"][0], "where": where})


@pytest.mark.parametrize("change", [
    lambda d: d["sources"].append({"field": "weighted", "where": "table", "words": "weighted"}),   # not stated
    lambda d: d["sources"][0].update(words="  "),
    lambda d: d["sources"][0].update(where="elsewhere"),
    lambda d: d["sources"][0].update(field="quote"),
    lambda d: d["sources"][0].update(extra=1),
    lambda d: d.pop("sources"),
    lambda d: d["sources"].append(dict(d["sources"][0])),   # the same line twice
    lambda d: d["sources"][0].update(field=1),
    lambda d: d["sources"][0].update(where=None),
    lambda d: d["sources"][0].update(words=["x"]),
    lambda d: d.update(sources={"field": "tails"}),
])
def test_bad_sources_invalid(change):
    d = _reg()
    change(d)
    with pytest.raises(InvalidReply):
        parse_reply(json.dumps(d), "p", "t")


def test_the_same_source_line_twice_is_named_as_such():
    d = _reg()
    d["sources"].append(dict(d["sources"][0]))
    with pytest.raises(InvalidReply, match="a source is given twice"):
        parse_reply(json.dumps(d), "p", "t")


def test_a_note_may_have_more_than_one_source():
    # medical retest: one sentence for the score rows, another for the change row
    from table_check.reading.reply import parse_reply_full
    d = _reg()
    first = d["sources"][0]
    d["sources"].append({**first, "words": first["words"] + " And a second sentence."})
    d["sources"].append({**first, "where": "paper" if first["where"] == "table" else "table"})
    table, sources = parse_reply_full(json.dumps(d, ensure_ascii=False), "p", "t")
    assert [s.field for s in sources].count(first["field"]) == 3
