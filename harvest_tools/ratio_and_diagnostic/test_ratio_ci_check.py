"""Known-answer test: honest triples must not flag, planted errors must."""
import math, random
from ratio_ci_check import check

def phi(z): return 0.5 * math.erfc(-z / math.sqrt(2))

def make(rng):
    b = rng.uniform(-1.2, 1.2); se = rng.uniform(0.05, 0.6)
    est, lo, hi = math.exp(b), math.exp(b - 1.96 * se), math.exp(b + 1.96 * se)
    p = 2 * (1 - phi(abs(b / se)))
    return est, lo, hi, p

def fmt(est, lo, hi, p, rng):
    lab = rng.choice(['OR', 'aOR', 'HR', 'RR', 'odds ratio', 'hazard ratio', 'adjusted OR'])
    sep = rng.choice(['-', '\u2013', ' to ', ', '])
    ps = 'p < 0.001' if p < 0.001 else f'p = {p:.3f}'
    style = rng.choice([0, 1, 2])
    if style == 0: return f'({lab} {est:.2f}, 95% CI {lo:.2f}{sep}{hi:.2f}, {ps}).'
    if style == 1: return f'{lab} = {est:.2f} (95% CI: {lo:.2f}{sep}{hi:.2f}; {ps}).'
    return f'{lab} was {est:.2f} [95% CI {lo:.2f}{sep}{hi:.2f}], {ps}.'

def test_honest_never_flags():
    rng = random.Random(1); bad = 0
    for _ in range(20000):
        bad += bool(check(fmt(*make(rng), rng)))
    assert bad == 0, bad

def test_planted_estimate_outside():
    rng = random.Random(2); hit = 0; n = 0
    while n < 3000:
        est, lo, hi, p = make(rng)
        est2 = hi * rng.uniform(1.15, 2.0) if rng.random() < .5 else lo / rng.uniform(1.15, 2.0)
        if est2 < lo - 0.02 or est2 > hi + 0.02:
            n += 1; hit += bool(check(fmt(est2, lo, hi, p, rng)))
    assert hit == n, (hit, n)

def test_planted_p_contradicts_interval():
    rng = random.Random(3); hit = 0; n = 0
    while n < 3000:
        est, lo, hi, p = make(rng)
        if lo > 1.03 or hi < 0.97: p2 = rng.uniform(0.06, 0.9)
        elif lo < 0.97 and hi > 1.03: p2 = rng.uniform(0.001, 0.04)
        else: continue
        n += 1; hit += bool(check(fmt(est, lo, hi, p2, rng)))
    assert hit == n, (hit, n)

def test_borderline_goes_the_papers_way():
    assert check('OR 1.50 (95% CI 1.00-2.25, p = 0.049)') == []
    assert check('HR 0.80 (95% CI 0.64-1.00), p = 0.06') == []
    assert check('OR 2.0 (95% CI 1.1-2.0)') == []
    assert check('HR=0.49, 95% CI=0.41-0.60, P =0.31, I2 =16%') == []

if __name__ == '__main__':
    for k, v in list(globals().items()):
        if k.startswith('test_'): v(); print('ok', k)
