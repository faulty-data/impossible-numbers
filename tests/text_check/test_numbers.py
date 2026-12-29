import pytest
from text_check.numbers import printed_p, magnitude_interval
from text_check.recompute import p_range, Malformed

A = lambda x: pytest.approx(x, abs=2e-6)

def test_magnitude_interval_rounded_or_cut():
    assert magnitude_interval("2.10") == (A(2.095), A(2.11))
    assert magnitude_interval("-2.10") == (A(2.095), A(2.11))
    assert magnitude_interval(".25") == (A(0.245), A(0.26))
    assert magnitude_interval("12") == (A(11.5), A(13))

def test_printed_p_exact():
    p = printed_p("=", ".045")
    assert (p.lo, p.hi, p.lo_closed, p.hi_closed) == (A(0.0445), A(0.046), True, False)

def test_p_zero_is_below_half_unit():
    p = printed_p("=", ".000")
    assert (p.lo, p.hi) == (0.0, A(0.001))
    assert p.wholly_below(0.05)

def test_printed_p_bounds():
    assert printed_p("<", ".05").wholly_below(0.05)
    assert not printed_p("=", ".05").wholly_below(0.05)
    assert not printed_p("=", ".05").wholly_at_or_above(0.05)
    assert printed_p(">", ".05").wholly_at_or_above(0.05)
    assert printed_p("<=", ".05").meets(0.05, 0.06)
    assert not printed_p("<", ".05").meets(0.05, 0.06)

def test_printed_p_scientific():
    p = printed_p("=", "4.5e-3")
    assert (p.lo, p.hi) == (A(0.00445), A(0.0046))

@pytest.mark.parametrize("kind,stat,df1,df2,tails,lo,hi", [
    ("t", "2.10", "28", None, 2, 0.043924, 0.045340),
    ("F", "3.20", "2", "57", 2, 0.047751, 0.048400),
    ("chi2", "3.84", "1", None, 2, 0.049746, 0.050193),
    ("r", ".25", "98", None, 2, 0.008991, 0.014020),
    ("z", "2.33", None, None, 2, 0.019284, 0.020072),
    ("t", "1.20", "30", None, 2, 0.235727, 0.241449),
    ("chi2", "12.40", "3", None, 2, 0.006103, 0.006146),
    ("t", "1.70", "45", None, 2, 0.094154, 0.096986),
    ("t", "2.50", "30", None, 2, 0.017699, 0.018327),
    ("F", "4.00", "1", "120", 2, 0.047486, 0.047896),
    ("t", "1.80", "40", None, 1, 0.038907, 0.040106),
    ("t", "2.05", "27.4", None, 2, 0.048976, 0.050586),
])
def test_p_range(kind, stat, df1, df2, tails, lo, hi):
    got = p_range(kind, stat, df1, df2, tails)
    assert got == (A(lo), A(hi))

@pytest.mark.parametrize("kind,stat,df1,df2", [
    ("r", "1.20", "98", None), ("chi2", "-3.1", "2", None), ("F", "-1.0", "1", "20"), ("F", "2.0", "1.6", "40"),
])
def test_malformed(kind, stat, df1, df2):
    with pytest.raises(Malformed):
        p_range(kind, stat, df1, df2)
