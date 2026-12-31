# SPDX-License-Identifier: Apache-2.0
"""Rounding and formatting helpers shared by scaling and unit conversion."""

from __future__ import annotations

import math
from fractions import Fraction

# Fractions that can be measured with cups, ounces and pounds.
FRACTIONS = [
    Fraction(1, 4),
    Fraction(1, 3),
    Fraction(1, 2),
    Fraction(2, 3),
    Fraction(3, 4),
]
# Measuring spoons also come in 1/8.
SPOON_FRACTIONS = [Fraction(1, 8), *FRACTIONS]


def half_up(value: float) -> int:
    """Round half up (unlike `round`, which rounds half to even)."""
    return math.floor(value + 0.5)


def format_decimal(value: float) -> str:
    """Format with at most 2 decimals and no trailing zeros."""
    return f"{round(value, 2):.2f}".rstrip("0").rstrip(".")


def format_fraction(value: Fraction) -> str:
    """Format as a whole number, a fraction, or a mixed number (e.g. "1 1/3")."""
    whole, remainder = divmod(value.numerator, value.denominator)
    if remainder == 0:
        return str(whole)
    fraction = f"{remainder}/{value.denominator}"
    return f"{whole} {fraction}" if whole else fraction


def nearest_fraction(value: float, fractions: list[Fraction]) -> Fraction:
    """Nearest whole number plus one of `fractions` (never zero)."""
    candidates = [
        Fraction(whole) + fraction
        for whole in range(int(value) + 2)
        for fraction in [Fraction(0), *fractions]
    ]
    return min(
        (c for c in candidates if c > 0),
        key=lambda c: abs(float(c) - value),
    )


def format_spoons(value: float) -> str:
    """Format a teaspoon or tablespoon amount with measurable fractions."""
    return format_fraction(nearest_fraction(value, SPOON_FRACTIONS))
