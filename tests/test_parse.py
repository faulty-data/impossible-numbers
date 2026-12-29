from fractions import Fraction as F
from decimal import Decimal
import pytest
from table_check.parse import parse_printed, interval, same_printed

def iv(raw, **kw):
    i = interval(parse_printed(raw), **kw); return (i.lo, i.hi)

def test_basic_two_decimals():
    p = parse_printed("0.12")
    assert p.value == Decimal("0.12") and p.decimals == 2
    assert iv("0.12") == (F("0.115"), F("0.125"))

def test_trailing_zero_kept():
    assert parse_printed("0.120").decimals == 3
    assert iv("0.120") == (F("0.1195"), F("0.1205"))

@pytest.mark.parametrize("raw", ["−0.25", "–0.25", "‒0.25", "-0.25", "－0.25"])
def test_minus_forms(raw):
    assert parse_printed(raw).value == Decimal("-0.25")

def test_leading_point():
    assert parse_printed("-.05").value == Decimal("-0.05")

@pytest.mark.parametrize("raw", ["—", "–", "-", "", "n.a."])
def test_dash_alone_is_missing(raw):
    assert parse_printed(raw).value is None

def test_thousands():
    assert parse_printed("1,234").value == Decimal("1234")
    assert parse_printed("12,345.6").value == Decimal("12345.6")
    assert parse_printed("1 234").value == Decimal("1234")
    assert iv("1,234") == (F("1233.5"), F("1234.5"))

@pytest.mark.parametrize("raw", ["0,5", "1,23"])
def test_ambiguous_comma_is_unparsed(raw):
    assert parse_printed(raw).value is None

def test_percent():
    p = parse_printed("45.2%")
    assert p.is_percent and p.value == Decimal("45.2")
    assert iv("45.2%") == (F("45.15"), F("45.25"))

def test_brackets_and_markers():
    assert parse_printed("(0.02)").bracket == "()"
    assert parse_printed("[2.10]").bracket == "[]"
    assert parse_printed("0.03**").marker == "**"
    assert parse_printed("0.03 **").marker == "**"
    assert parse_printed("0.30†").marker == "†"
    assert parse_printed("0.30+").marker == "+"
    p = parse_printed("+0.30"); assert p.marker == "" and p.value == Decimal("0.30")

def test_bounds_need_limits():
    assert parse_printed("<.001").bound == "<"
    assert iv("p < 0.001", floor=F(0)) == (F(0), F("0.001"))
    assert iv("≤.05", floor=F(0)) == (F(0), F("0.05"))
    with pytest.raises(ValueError):
        interval(parse_printed("<.001"))

def test_signed_zero_and_floor():
    assert iv("-0.00") == (F("-0.005"), F(0))
    assert iv("0.00") == (F("-0.005"), F("0.005"))
    assert iv("0.00", floor=F(0)) == (F(0), F("0.005"))

def test_wholly_out_of_range_raises_instead_of_clipping():
    from table_check.parse import OutOfRange
    assert issubclass(OutOfRange, ValueError)
    for raw in ("1.20", "-0.30"):
        with pytest.raises(OutOfRange):
            interval(parse_printed(raw), floor=F(0), ceiling=F(1))
    assert iv("1.00", floor=F(0), ceiling=F(1)) == (F("0.995"), F(1))     # overlap still clips
    assert iv("0.00", floor=F(0), ceiling=F(1)) == (F(0), F("0.005"))

def test_exponent():
    assert iv("1.2e-05") == (F("1.15e-5"), F("1.25e-5"))

def test_same_printed():
    sp = lambda a, b: same_printed(parse_printed(a), parse_printed(b))
    assert sp("−0.25", "-0.25") and sp("1,234", "1234") and sp("—", "–")
    assert not sp("0.25", "0.250") and not sp("0.03**", "0.03*")

LOOKALIKES = "∗⁎＊✱"
def test_asterisk_lookalikes_are_marks_and_normalised():
    from table_check.parse import norm_marker
    for ch in LOOKALIKES:
        p = parse_printed(f"0.12{ch}{ch}")
        assert p.marker == "**" and p.value == Decimal("0.12"), ch
        assert parse_printed(f"(0.12){ch}").marker == "*"
        assert norm_marker(ch) == "*"
    assert norm_marker("a†b＊") == "a†b*"
    assert parse_printed("0.12**").marker == "**" and parse_printed("0.12†").marker == "†"
    assert same_printed(parse_printed("0.12∗"), parse_printed("0.12*"))
    assert not same_printed(parse_printed("0.12∗"), parse_printed("0.12**"))


@pytest.mark.parametrize("raw", ["− 0.80", "- 0.80", "– 0.80", "−\u00a00.80"])
def test_a_minus_set_apart_from_its_number(raw):
    assert parse_printed(raw).value == Decimal("-0.80")

def test_a_set_apart_minus_with_marker_and_brackets():
    p = parse_printed("− 0.80**")
    assert p.value == Decimal("-0.80") and p.marker == "**" and p.decimals == 2 and p.negative
    p = parse_printed("(− 0.12)")
    assert p.value == Decimal("-0.12") and p.bracket == "()"
    assert parse_printed("- 1.5").value == Decimal("-1.5")

@pytest.mark.parametrize("raw", ["— 0.80", "‒ 0.80", "﹣ 0.80", "－ 0.80", "— 0.80**"])
def test_other_minus_characters_read_only_directly_before_the_number(raw):
    assert parse_printed(raw).value is None

def test_currency_sign_before_the_digits():
    p = parse_printed("$8,895")
    assert p.value == Decimal("8895") and p.raw == "$8,895"
    assert parse_printed("−$1,200").value == Decimal("-1200")
    assert parse_printed("- $1,200").value == Decimal("-1200")
    p = parse_printed("($3.50)")
    assert p.value == Decimal("3.50") and p.bracket == "()" and p.decimals == 2
    for sign in "£€¥":
        assert parse_printed(f"{sign}12").value == Decimal("12")

@pytest.mark.parametrize("raw", ["$ 8,895", "$", "$$5", "5$", "$−5", "−$ 5"])
def test_currency_sign_misplaced_is_not_read(raw):
    assert parse_printed(raw).value is None


@pytest.mark.parametrize("raw", ["0.00E?00", "1e1_0", "1e_10", "1E+-3", "1e٣", "1e 3", "1e"])
def test_an_exponent_that_is_not_a_plain_signed_number_is_missing(raw):
    assert parse_printed(raw).value is None          # not a number, and no crash


@pytest.mark.parametrize("raw,value,exponent", [("1.2E−03", "1.2E-3", -3), ("1.2e-03", "1.2E-3", -3),
                                                ("5E+2", "5E+2", 2), ("0.00E00", "0.00", 0), ("3e5", "3E+5", 5)])
def test_a_plain_signed_exponent_still_parses(raw, value, exponent):
    p = parse_printed(raw)
    assert p.value == Decimal(value) and p.exponent == exponent
