"""Tail areas against published critical values and against closed forms."""
import math

import pytest

from lead_tools import dists as d


def close(got, want, rel=1e-6):
    return math.isclose(got, want, rel_tol=rel, abs_tol=0)


# Printed tables: P(|T| > t) = 0.05 at the 0.975 point, 0.01 at the 0.995 point.
@pytest.mark.parametrize("df,t,p", [
    (1, 12.7062047, 0.05), (2, 4.30265273, 0.05), (5, 2.57058184, 0.05), (10, 2.22813885, 0.05),
    (30, 2.04227246, 0.05), (120, 1.97993041, 0.05), (1000, 1.96233908, 0.05), (math.inf, 1.95996398, 0.05),
    (1, 63.6567412, 0.01), (10, 3.16927267, 0.01), (30, 2.74999565, 0.01), (120, 2.61742115, 0.01)])
def test_t_critical_values(df, t, p):
    assert close(d.t_two_tailed(t, df), p)
    assert close(d.t_two_tailed(-t, df), p)
    assert close(d.t_sf(t, df), p / 2) and close(d.t_sf(-t, df), 1 - p / 2)
    assert close(d.t_isf(p / 2, df), t)


@pytest.mark.parametrize("df1,df2,f", [
    (1, 1, 161.447639), (1, 10, 4.96460274), (5, 10, 3.32583453), (10, 20, 2.34787757), (3, 30, 2.92227719),
    (4, 120, 2.44723652)])
def test_f_critical_values(df1, df2, f):
    assert close(d.f_sf(f, df1, df2), 0.05)
    assert close(d.f_sf(1 / f, df2, df1), 0.95)               # the lower tail, by the reciprocal


@pytest.mark.parametrize("df,x", [(1, 3.84145882), (2, 5.99146455), (3, 7.81472790), (4, 9.48772904),
                                  (5, 11.0704977), (10, 18.3070381)])
def test_chi_square_critical_values(df, x):
    assert close(d.chi2_sf(x, df), 0.05)


@pytest.mark.parametrize("z,p", [(1.0, 0.158655254), (1.644853627, 0.05), (1.959963985, 0.025), (3.0, 1.34989803e-3),
                                 (5.0, 2.86651572e-7), (-1.0, 0.841344746)])
def test_normal(z, p):
    assert close(d.normal_sf(z), p) and close(d.normal_isf(p), z)


def _t_exact(t, df):
    """The finite sums in the angle atan(t / sqrt(df)), two-tailed."""
    a = math.atan(t / math.sqrt(df))
    if df % 2:
        term, total = math.cos(a), 0.0
        for k in range(1, (df - 1) // 2 + 1):
            total += term
            term *= math.cos(a) ** 2 * 2 * k / (2 * k + 1)
        return 1 - 2 / math.pi * (a + math.sin(a) * total)
    term = total = 1.0
    for k in range(1, df // 2):
        term *= math.cos(a) ** 2 * (2 * k - 1) / (2 * k)
        total += term
    return 1 - math.sin(a) * total


@pytest.mark.parametrize("df", [1, 2, 3, 4, 7, 8, 25, 60, 301, 1000])
def test_t_against_the_closed_form(df):
    for t in (0.001, 0.1, 0.7, 1.0, 1.9, 2.6, 3.4):
        assert close(d.t_two_tailed(t, df), _t_exact(t, df), 1e-9)


@pytest.mark.parametrize("df2", [1, 2, 5, 40, 999, 10 ** 6, 10 ** 8])
def test_f_with_two_over_df2_has_a_closed_form(df2):
    for f in (0.001, 0.5, 1.0, 3.0, 20.0, 150.0):
        want = math.exp(-df2 / 2 * math.log1p(2 * f / df2))
        assert close(d.f_sf(f, 2, df2), want, 1e-9 if df2 <= 10 ** 6 else 1e-7)     # 1 - x is near rounding there
        low = -math.expm1(-df2 / 2 * math.log1p(2 * f / df2))
        assert close(d.f_sf(1 / f, df2, 2), low, 1e-8 if df2 <= 10 ** 6 else 1e-7)


def test_links_between_the_distributions():
    for t in (0.3, 1.7, 4.0, 11.0):
        for df in (1, 3, 17, 400):
            assert close(d.f_sf(t * t, 1, df), d.t_two_tailed(t, df), 1e-10)
        assert close(d.chi2_sf(t * t, 1), 2 * d.normal_sf(t), 1e-10)
        assert close(d.t_two_tailed(t, 1e9), 2 * d.normal_sf(t), 1e-5)


def test_ends():
    assert d.t_two_tailed(0, 5) == 1 and d.t_two_tailed(math.inf, 5) == 0
    assert d.f_sf(0, 2, 5) == 1 and d.f_sf(1e12, 3, 200) == 0 and d.f_sf(math.inf, 3, 5) == 0
    assert d.chi2_sf(0, 3) == 1 and d.chi2_sf(math.inf, 3) == 0
    assert d.normal_isf(0) == math.inf and d.normal_isf(1) == -math.inf
