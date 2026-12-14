"""A small dense solver and ridge regression. Pure Python floats.

Ridge standardizes every feature with the mean and population standard deviation of the
**training rows only** (the transform is never fit on data the forecast is evaluated on). The
intercept is the training mean of the target and is not penalized. A feature that does not vary
in training gets coefficient 0.

Objective, in standardized space: Σ (yᵢ − ȳ − zᵢ·w)² + λ‖w‖², so w = (ZᵀZ + λI)⁻¹ Zᵀ(y − ȳ).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass


class SingularSystemError(ValueError):
    """The system has no unique solution."""


def solve(matrix: Sequence[Sequence[float]], rhs: Sequence[float]) -> list[float]:
    """Solve A x = b by Gaussian elimination with partial pivoting."""
    n = len(rhs)
    if len(matrix) != n or any(len(row) != n for row in matrix):
        raise ValueError("The matrix must be square and match the right-hand side.")
    a = [[*map(float, row), float(b)] for row, b in zip(matrix, rhs, strict=True)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            raise SingularSystemError("The system is singular.")
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(col + 1, n):
            factor = a[r][col] / a[col][col]
            if factor:
                for c in range(col, n + 1):
                    a[r][c] -= factor * a[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (a[r][n] - sum(a[r][c] * x[c] for c in range(r + 1, n))) / a[r][r]
    return x


@dataclass(frozen=True)
class Ridge:
    means: tuple[float, ...]
    scales: tuple[float, ...]  # 0.0 marks a constant feature (ignored)
    coefficients: tuple[float, ...]  # in standardized units
    intercept: float
    alpha: float

    def predict(self, row: Sequence[float]) -> float:
        total = self.intercept
        for x, mean, scale, coef in zip(
            row, self.means, self.scales, self.coefficients, strict=True
        ):
            if scale:
                total += coef * (x - mean) / scale
        return total


def fit_ridge(rows: Sequence[Sequence[float]], targets: Sequence[float], alpha: float) -> Ridge:
    if not rows or len(rows) != len(targets):
        raise ValueError("Ridge needs at least one row and one target per row.")
    if alpha < 0:
        raise ValueError("alpha must be non-negative.")
    n, k = len(rows), len(rows[0])
    means = [sum(row[j] for row in rows) / n for j in range(k)]
    scales = []
    for j in range(k):
        variance = sum((row[j] - means[j]) ** 2 for row in rows) / n
        scales.append(math.sqrt(variance) if variance > 1e-24 else 0.0)
    active = [j for j in range(k) if scales[j]]
    y_mean = sum(targets) / n
    coefficients = [0.0] * k
    if active:
        z = [[(row[j] - means[j]) / scales[j] for j in active] for row in rows]
        centered = [y - y_mean for y in targets]
        gram = [
            [sum(r[a] * r[b] for r in z) + (alpha if a == b else 0.0) for b in range(len(active))]
            for a in range(len(active))
        ]
        moment = [
            sum(r[a] * c for r, c in zip(z, centered, strict=True)) for a in range(len(active))
        ]
        for j, w in zip(active, solve(gram, moment), strict=True):
            coefficients[j] = w
    return Ridge(tuple(means), tuple(scales), tuple(coefficients), y_mean, alpha)
