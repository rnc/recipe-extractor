# SPDX-License-Identifier: Apache-2.0
"""Tests for servings parsing and ingredient scaling."""

import pytest

from recipe_extractor.models import Ingredient, Recipe
from recipe_extractor.units.scale import (
    format_scaled_servings,
    parse_servings_number,
    scale_line,
    scale_recipe,
)

THIRD = 4 / 3  # 3 -> 4 servings


def test_parse_servings_number() -> None:
    assert parse_servings_number("4 servings") == 4
    assert parse_servings_number("Serves 6") == 6
    assert parse_servings_number("Makes 12 cookies") == 12
    assert parse_servings_number("4-6 servings") == 4
    assert parse_servings_number(None) is None
    assert parse_servings_number("a few") is None


def test_format_scaled_servings() -> None:
    assert format_scaled_servings("4 servings", 2) == "2 servings"
    assert format_scaled_servings("Serves 6", 3) == "Serves 3"
    assert format_scaled_servings("4-6 servings", 2) == "2 servings"
    assert format_scaled_servings("4 servings", 2.5) == "2.5 servings"
    assert format_scaled_servings(None, 2) == "2"


@pytest.mark.parametrize(
    ("line", "factor", "expected"),
    [
        # Ranges: whole numbers for countable items, never "5-6 1/2".
        ("3-4 cloves garlic, minced", THIRD, "4-5 cloves garlic, minced"),
        ("3-4 cloves garlic, minced", 1.5, "5-6 cloves garlic, minced"),
        ("3 to 4 cloves garlic", 1.5, "5-6 cloves garlic"),
        ("2-3 cloves garlic", 0.5, "1-2 cloves garlic"),
        ("2-3 cloves garlic", 0.1, "1 cloves garlic"),
        # Metric: decimals, no false precision, never fractions.
        ("200 ml milk", THIRD, "270 ml milk"),
        ("150g butter", THIRD, "200g butter"),
        ("150g butter", 1.5, "230g butter"),
        ("100 ml cream", 1.001112, "100 ml cream"),
        ("1 ml vanilla", 1.1112, "1.1 ml vanilla"),
        ("0.5 ml extract", 0.8888, "0.4 ml extract"),
        ("30 g sugar", 1.6, "48 g sugar"),
        ("700 g flour", THIRD, "930 g flour"),
        ("0.5 kg potatoes", THIRD, "0.67 kg potatoes"),
        ("0.5 kg potatoes", 0.75, "0.38 kg potatoes"),
        ("1 l stock", 7 / 6, "1.17 l stock"),
        # Spoons and cups: cooking fractions.
        ("1/3 cup oil", THIRD, "1/2 cup oil"),
        ("1/2 tsp salt", THIRD, "2/3 tsp salt"),
        ("1 1/2 cups sugar", THIRD, "2 cups sugar"),
        ("1-2 tbsp honey", THIRD, "1 1/3-2 2/3 tbsp honey"),
        ("1/2 tsp salt", 0.2, "1 pinch of salt"),
        ("1 tbsp black pepper", 0.04, "1 pinch of black pepper"),
        ("1/4 tsp salt", 0.5, "1/8 tsp salt"),
        ("1/4-1/2 tsp cumin", 0.2, "1 pinch of cumin"),
        ("1/4-1/2 tsp cumin", 0.4, "1/8-1/4 tsp cumin"),
        ("½ cup milk", 1.5, "3/4 cup milk"),
        ("1½ cups flour", 2, "3 cups flour"),
        # Countable items.
        ("2 eggs", THIRD, "3 eggs"),
        ("2 eggs", 0.75, "2 eggs"),
        ("2 (14oz) cans tomatoes", THIRD, "3 (14oz) cans tomatoes"),
        ("1/2 onion", 1.5, "1 onion"),
        ("1/2 onion", THIRD, "1/2 onion"),
        # Unchanged.
        ("Salt to taste", 2, "Salt to taste"),
        ("3-inch piece ginger", 2, "3-inch piece ginger"),
        ("2 eggs", 1.0, "2 eggs"),
    ],
)
def test_scale_line(line: str, factor: float, expected: str) -> None:
    assert scale_line(line, factor) == expected


def test_scale_line_metric_has_no_fractions_or_long_decimals() -> None:
    for factor in (0.3, 0.7, 1 / 3, 2 / 3, 1.1, 1.7, 2.3, 7 / 3):
        for line in ("250 ml milk", "125g butter", "0.4 kg beef", "1.5 l water"):
            scaled = scale_line(line, factor)
            quantity = scaled.split()[0].rstrip("gmlk")
            assert "/" not in scaled
            assert len(quantity.partition(".")[2]) <= 2


def _recipe() -> Recipe:
    lines = [
        "3-4 cloves garlic, minced",
        "200 ml milk",
        "150g butter",
        "1/3 cup oil",
        "1 egg",
        "2 tsp salt",
        "Salt to taste",
    ]
    return Recipe.model_validate(
        {
            "title": "Test",
            "servings": "3 servings",
            "ingredients": [{"raw": line, "original_raw": line} for line in lines],
        }
    )


def _raws(recipe: Recipe) -> list[str]:
    return [ing.raw for ing in recipe.ingredients]


def test_scale_recipe_updates_servings_and_ingredients() -> None:
    scaled = scale_recipe(_recipe(), 4)
    assert scaled.servings == "4 servings"
    assert scaled.base_servings == 3
    assert _raws(scaled) == [
        "4-5 cloves garlic, minced",
        "270 ml milk",
        "200g butter",
        "1/2 cup oil",
        "1 egg",
        "2 2/3 tsp salt",
        "Salt to taste",
    ]
    assert scaled.ingredients[0].base_raw == "3-4 cloves garlic, minced"


def test_scale_recipe_round_trip_returns_original() -> None:
    original = _recipe()
    recipe = original
    for target in (4, 3, 5, 2.5, 3):
        recipe = scale_recipe(recipe, target)
    assert _raws(recipe) == _raws(original)
    assert recipe.servings == "3 servings"


def test_scale_recipe_round_trip_survives_json() -> None:
    original = _recipe()
    scaled = scale_recipe(original, 4)
    reloaded = Recipe.model_validate_json(scaled.model_dump_json())
    back = scale_recipe(reloaded, 3)
    assert _raws(back) == _raws(original)


def test_scale_recipe_old_json_without_baseline_still_loads() -> None:
    recipe = Recipe.model_validate(
        {"servings": "4", "ingredients": [{"raw": "200g flour"}]}
    )
    assert recipe.base_servings is None
    assert recipe.ingredients[0].base_raw is None
    assert _raws(scale_recipe(recipe, 2)) == ["100g flour"]


def test_scale_recipe_rebases_after_edit() -> None:
    scaled = scale_recipe(_recipe(), 4)
    # The user edits an ingredient; the UI clears the baseline.
    edited = scaled.model_copy(update={"base_servings": None})
    edited.ingredients[1] = edited.ingredients[1].model_copy(
        update={"raw": "300 ml milk", "original_raw": "300 ml milk"}
    )
    rescaled = scale_recipe(edited, 2)
    assert rescaled.ingredients[1].raw == "150 ml milk"
    assert rescaled.base_servings == 4


def test_scale_recipe_rebases_when_an_ingredient_was_added() -> None:
    scaled = scale_recipe(_recipe(), 4)
    added = scaled.model_copy(
        update={"ingredients": [*scaled.ingredients, Ingredient(raw="4 eggs")]}
    )
    rescaled = scale_recipe(added, 2)
    assert rescaled.ingredients[-1].raw == "2 eggs"
    assert rescaled.base_servings == 4


def test_scale_recipe_preserves_unit_system() -> None:
    recipe = Recipe(
        title="Cake",
        servings="4 servings",
        ingredients=[
            Ingredient(
                raw="2 cups all-purpose flour", original_raw="2 cups all-purpose flour"
            )
        ],
        steps=[],
        unit_system="metric",
    )
    scaled = scale_recipe(recipe, 2)
    assert scaled.unit_system == "metric"
    assert scaled.ingredients[0].raw.startswith("1 cup")
    # 2 cups flour scaled from 4 to 2 servings => 1 cup = 120g.
    assert scaled.ingredients[0].converted is not None
    assert "120g" in scaled.ingredients[0].converted


def test_scale_recipe_requires_servings() -> None:
    recipe = Recipe(title="Cake", servings=None, ingredients=[Ingredient(raw="1 egg")])
    with pytest.raises(ValueError):
        scale_recipe(recipe, 2)


def test_scale_recipe_rejects_non_positive_target() -> None:
    recipe = Recipe(
        title="Cake", servings="4 servings", ingredients=[Ingredient(raw="1 egg")]
    )
    with pytest.raises(ValueError):
        scale_recipe(recipe, 0)
