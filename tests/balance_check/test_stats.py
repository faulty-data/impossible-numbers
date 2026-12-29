import math

import numpy as np
import pytest
from scipy import stats

from balance_check.stats import (
    u_binary_two, u_categorical, u_continuous_k, u_continuous_two,
)


def test_two_arm_matches_t_test_when_rounding_is_tiny():
    u = u_continuous_two(50.00, 50.80, 10.00, 10.00, 100, 100, 1e-6)
    assert u == pytest.approx(0.572248, abs=1e-4)


def test_identical_means_with_coarse_rounding_are_not_p_of_one():
    u = u_continuous_two(50, 50, 10, 10, 100, 100, 1.0, max_rounding_share=1.0)
    assert 0.5 < u < 1.0


def test_lattice_mid_p_is_even_over_honest_draws():
    # SE of a mean 3/sqrt(50) = 0.42; step 0.2 is about half of it
    rng = np.random.default_rng(7)
    us = []
    for _ in range(20000):
        mu = 20 + rng.uniform(0, 1)
        a = rng.normal(mu, 3, 50)
        b = rng.normal(mu, 3, 50)
        r = lambda x: round(x * 5) / 5
        us.append(u_continuous_two(r(a.mean()), r(b.mean()),
                                   r(a.std(ddof=1)), r(b.std(ddof=1)), 50, 50, 0.2))
    us = np.array(us)
    assert abs(us.mean() - 0.5) < 0.01
    assert abs((us < 0.05).mean() - 0.05) < 0.01


def test_two_arm_skipped_when_step_exceeds_se_of_a_mean():
    # SE of a mean 3/sqrt(50) = 0.42 < step 1
    assert u_continuous_two(20, 21, 3, 3, 50, 50, 1.0) is None


def test_fisher_mid_p():
    assert u_binary_two(10, 50, 10, 50) > 0.5
    assert u_binary_two(5, 50, 25, 50) < 1e-4


def test_anova_matches_scipy_when_rounding_is_negligible():
    means, sds, ns = [10.0, 11.0, 12.5], [3.0, 3.5, 2.8], [40, 45, 50]
    u = u_continuous_k(means, sds, ns, 1e-9, 0.5)
    N, k = sum(ns), 3
    grand = sum(m * n for m, n in zip(means, ns)) / N
    ssb = sum(n * (m - grand) ** 2 for m, n in zip(means, ns))
    ssw = sum((n - 1) * s * s for s, n in zip(sds, ns))
    F = (ssb / (k - 1)) / (ssw / (N - k))
    assert u == pytest.approx(stats.f.sf(F, k - 1, N - k), abs=1e-6)


def test_anova_tied_means_are_not_p_of_one():
    # SE of a mean 10/sqrt(100) = 1.0; step 1
    u = u_continuous_k([50, 50, 50], [10, 10, 10], [100, 100, 100], 1.0, 1.0)
    assert 0.5 < u < 1.0


def test_anova_skipped_when_rounding_dominates():
    # smallest SE = 3/sqrt(50) = 0.42; step 1 is more than half of it
    assert u_continuous_k([10, 11, 12], [3, 3, 3], [50, 50, 50], 1.0, 0.5) is None


def test_chi_square_skipped_when_expected_below_five():
    assert u_categorical([[2, 3, 1], [48, 47, 49]], 5) is None
    u = u_categorical([[20, 25, 22], [30, 25, 28]], 5)
    assert u == pytest.approx(stats.chi2_contingency([[20, 25, 22], [30, 25, 28]],
                                                     correction=False)[1], abs=1e-9)
