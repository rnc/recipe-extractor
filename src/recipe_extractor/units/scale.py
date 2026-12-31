# SPDX-License-Identifier: Apache-2.0
"""Servings parsing and ingredient scaling.

Scaling works on the ingredient text: the leading quantity (or range) is replaced
by a scaled value rounded the way the unit is measured in a kitchen. Scaling is
always done from a stored baseline (`Ingredient.base_raw` at
`Recipe.base_servings`), so going back to the original servings restores the
original text exactly.
"""

from __future__ import annotations

import re
from fractions import Fraction

from recipe_extractor.models import Ingredient, Recipe
from recipe_extractor.units.convert import convert_recipe
from recipe_extractor.units.parse import normalize_fractions, parse_fraction_or_float
from recipe_extractor.units.rounding import (
    FRACTIONS,
    format_decimal,
    format_fraction,
    format_spoons,
    half_up,
    nearest_fraction,
)

_NUM = r"\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?"

_SERVINGS_RE = re.compile(
    r"(?P<num>\d+(?:\.\d+)?(?:\s+\d+/\d+)?|\d+/\d+)"
    r"(?:\s*(?:-|–|to)\s*(?P<max>\d+(?:\.\d+)?(?:\s+\d+/\d+)?|\d+/\d+))?"
)

# "3-4 cloves garlic", "1 1/2 cups sugar", "150g butter", "2 (14oz) cans tomatoes".
# The quantity must be followed by whitespace, a letter or "(", so "3-inch piece"
# is not treated as a quantity.
_LEADING_QUANTITY_RE = re.compile(
    rf"^\s*(?P<lo>{_NUM})(?:\s*(?:-|–|—|to)\s*(?P<hi>{_NUM}))?"
    r"(?P<rest>(?:\s|[A-Za-z(]).*|)$",
    re.IGNORECASE,
)
_FIRST_WORD_RE = re.compile(r"\s*([A-Za-z]+)")

# Metric amounts are shown as decimals, never fractions.
_METRIC_SMALL = {
    "g",
    "gram",
    "grams",
    "ml",
    "milliliter",
    "milliliters",
    "millilitre",
    "millilitres",
}
_METRIC_LARGE = {
    "kg",
    "kilogram",
    "kilograms",
    "l",
    "liter",
    "liters",
    "litre",
    "litres",
}
_METRIC_DL = {"dl", "deciliter", "deciliters"}
# US/imperial measures are shown as cooking fractions.
_TEASPOONS = {"tsp", "teaspoon", "teaspoons"}
_TABLESPOONS = {"tbsp", "tablespoon", "tablespoons", "tbs"}
_US_BULK = {
    "cup",
    "cups",
    "oz",
    "ounce",
    "ounces",
    "fl",
    "lb",
    "lbs",
    "pound",
    "pounds",
    "pint",
    "pints",
    "quart",
    "quarts",
    "stick",
    "sticks",
}
# Anything below the smallest measuring spoon (1/8 tsp) is a pinch.
_PINCH_BELOW_TSP = 1 / 8


def parse_servings_number(servings: str | None) -> float | None:
    """Extract the primary servings/portion count from a free-text servings string."""
    if not servings:
        return None
    match = _SERVINGS_RE.search(servings)
    if not match:
        return None
    value = parse_fraction_or_float(match.group("num"))
    if value is None or value <= 0:
        return None
    return value


def format_scaled_servings(original: str | None, target: float) -> str:
    """Return a servings string updated to the target count."""
    target_text = format_decimal(target)
    if not original:
        return target_text

    match = _SERVINGS_RE.search(original)
    if not match:
        return f"{original} (scaled to {target_text})"

    # Replace the first number/range with the target.
    return original[: match.start()] + target_text + original[match.end() :]


def _round_metric(value: float, unit: str) -> str:
    """Round a metric amount to a precision that can actually be measured."""
    if unit in _METRIC_LARGE:
        rounded = half_up(value * 100) / 100
    elif unit in _METRIC_DL or value < 10:
        rounded = half_up(value * 10) / 10
    elif value < 100:
        rounded = float(half_up(value))
    else:
        rounded = float(half_up(value / 10) * 10)
    return format_decimal(rounded)


def _snap(value: float, unit: str, *, half_ok: bool) -> str:
    """Round a scaled quantity for the unit it is measured in."""
    if unit in _METRIC_SMALL | _METRIC_LARGE | _METRIC_DL:
        return _round_metric(value, unit)
    if unit in _TEASPOONS | _TABLESPOONS:
        return format_spoons(value)
    if unit in _US_BULK:
        return format_fraction(nearest_fraction(value, FRACTIONS))
    # Countable items (eggs, cloves, cans): whole numbers, halves only if the
    # original already had a fraction (e.g. "1/2 onion").
    step = 0.5 if half_ok else 1.0
    count = max(step, half_up(value / step) * step)
    return format_fraction(Fraction(count).limit_denominator(2))


def _pinch(rest: str) -> str:
    """Replace "<quantity> <spoon> <name>" by "1 pinch of <name>"."""
    name = _FIRST_WORD_RE.sub("", rest, count=1).strip()
    if not name:
        return "1 pinch"
    return f"1 pinch {name}" if name.startswith("of ") else f"1 pinch of {name}"


def scale_line(text: str, factor: float) -> str:
    """Scale the leading quantity (or range) of an ingredient line.

    Text without a leading number (e.g. "Salt to taste") is returned unchanged,
    as is any line when the factor is 1.
    """
    if factor == 1.0:
        return text
    match = _LEADING_QUANTITY_RE.match(normalize_fractions(text.strip()))
    if not match:
        return text
    low = parse_fraction_or_float(match.group("lo"))
    if low is None:
        return text
    high = parse_fraction_or_float(match.group("hi")) if match.group("hi") else None
    rest = match.group("rest")
    word = _FIRST_WORD_RE.match(rest)
    unit = word.group(1).lower() if word else ""

    if unit in _TEASPOONS | _TABLESPOONS:
        teaspoons = (high if high is not None else low) * factor
        if unit in _TABLESPOONS:
            teaspoons *= 3
        if teaspoons < _PINCH_BELOW_TSP:
            return _pinch(rest)

    half_ok = low != int(low)
    scaled_low = _snap(low * factor, unit, half_ok=half_ok)
    if high is None:
        return scaled_low + rest
    scaled_high = _snap(high * factor, unit, half_ok=half_ok)
    if scaled_low == scaled_high:
        return scaled_low + rest
    return f"{scaled_low}-{scaled_high}{rest}"


def scale_recipe(recipe: Recipe, target_servings: float) -> Recipe:
    """Scale a recipe to a target number of servings.

    Ingredients are always scaled from their stored baseline, so scaling back to
    the original servings gives the original text. If the baseline is missing or
    incomplete (first scale, or ingredients added or edited since), the recipe as
    it is now becomes the new baseline. The result is converted to the recipe's
    unit system.
    """
    if target_servings <= 0:
        raise ValueError("Target servings must be greater than zero.")

    has_baseline = recipe.base_servings is not None and all(
        ing.base_raw is not None for ing in recipe.ingredients
    )
    base = (
        recipe.base_servings if has_baseline else parse_servings_number(recipe.servings)
    )
    if base is None:
        raise ValueError("Could not determine the current number of servings.")

    factor = target_servings / base
    ingredients: list[Ingredient] = []
    for ing in recipe.ingredients:
        baseline = (
            ing.base_raw
            if has_baseline and ing.base_raw is not None
            else (ing.original_raw or ing.raw)
        )
        text = scale_line(baseline, factor)
        ingredients.append(
            ing.model_copy(
                update={
                    "raw": text,
                    "original_raw": text,
                    "base_raw": baseline,
                    "quantity": None,
                    "converted": None,
                }
            )
        )

    scaled = recipe.model_copy(
        update={
            "servings": format_scaled_servings(recipe.servings, target_servings),
            "ingredients": ingredients,
            "base_servings": base,
        }
    )
    if recipe.unit_system != "original":
        scaled = convert_recipe(scaled, recipe.unit_system)
    return scaled
