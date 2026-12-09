from basket_analytics.ingestion.data_cleaner import item_key, normalise_item_name
from basket_analytics.ingestion.item_categories import (
    _BY_CATEGORY,
    CATEGORIES,
    ITEM_CATEGORY,
    UNCATEGORISED,
    category_for,
)


def test_every_item_is_in_at_most_one_known_category():
    keys = [key for keys in _BY_CATEGORY.values() for key in keys]
    assert len(keys) == len(set(keys)) == len(ITEM_CATEGORY)
    assert set(_BY_CATEGORY) <= set(CATEGORIES)


def test_keys_are_already_normalised():
    for key in ITEM_CATEGORY:
        assert key == item_key(normalise_item_name(key))


def test_unknown_items_fall_back():
    assert category_for("whole milk") == "Dairy and eggs"
    assert category_for("organic products") == UNCATEGORISED
    assert category_for("never seen before") == UNCATEGORISED
