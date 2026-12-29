"""Small OLS with classical and HC1 robust SEs, standard library only (no numpy needed)."""
import math


def _solve(A, b):
    n = len(A); M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c])); M[c], M[p] = M[p], M[c]
        if abs(M[c][c]) < 1e-12: raise ValueError('singular design')
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                M[r] = [x - f * y for x, y in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] for i in range(n)]


def _inv(A):
    n = len(A)
    return [list(col) for col in zip(*[_solve(A, [1.0 if i == j else 0.0 for i in range(n)]) for j in range(n)])]


def ols(y, X, w=None):
    """y: list, X: list of rows (constant added here), w: optional weights. Returns b, se, se_hc1, z_hc1."""
    X = [[1.0] + list(r) for r in X]; n, k = len(X), len(X[0]); w = w or [1.0] * n
    XtX = [[sum(w[i] * X[i][a] * X[i][c] for i in range(n)) for c in range(k)] for a in range(k)]
    Xty = [sum(w[i] * X[i][a] * y[i] for i in range(n)) for a in range(k)]
    b = _solve(XtX, Xty); inv = _inv(XtX)
    e = [y[i] - sum(b[a] * X[i][a] for a in range(k)) for i in range(n)]
    s2 = sum(w[i] * e[i] ** 2 for i in range(n)) / (sum(w) - k)
    se = [math.sqrt(s2 * inv[a][a]) for a in range(k)]
    meat = [[sum((w[i] * e[i]) ** 2 * X[i][a] * X[i][c] for i in range(n)) for c in range(k)] for a in range(k)]
    V = [[sum(inv[a][p] * meat[p][q] * inv[q][c] for p in range(k) for q in range(k)) for c in range(k)] for a in range(k)]
    hc1 = [math.sqrt(V[a][a] * n / (n - k)) for a in range(k)]
    return b, se, hc1, [b[a] / hc1[a] for a in range(k)]


def p_two(z):
    return math.erfc(abs(z) / math.sqrt(2))
