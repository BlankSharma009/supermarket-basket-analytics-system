from datetime import date

import pytest

from basket_analytics.exceptions import ValidationError
from basket_analytics.models import Basket, BasketLine, LineFilter, QueryResult


def test_empty_filter_is_valid():
    LineFilter().validate()
    assert LineFilter().active_criteria == 0
    assert LineFilter(item_text="   ").active_criteria == 0


@pytest.mark.parametrize(
    "criteria",
    [
        LineFilter(member_number=0),
        LineFilter(member_number="1808"),  # type: ignore[arg-type]
        LineFilter(month=13),
        LineFilter(year=1066),
        LineFilter(date_from=date(2015, 2, 1), date_to=date(2015, 1, 1)),
        LineFilter(min_basket_size=5, max_basket_size=2),
        LineFilter(min_item_baskets=-1),
        LineFilter(item_text="x" * 101),
        LineFilter(on_date="2015-01-01"),  # type: ignore[arg-type]
        LineFilter(year=True),  # type: ignore[arg-type]
    ],
)
def test_invalid_filters(criteria):
    with pytest.raises(ValidationError):
        criteria.validate()


def test_basket_properties():
    basket = Basket(
        1,
        "1_2015-01-01",
        1,
        date(2015, 1, 1),
        1,
        (BasketLine(1, 1, "milk", 2), BasketLine(2, 2, "bread", 1)),
    )
    assert basket.distinct_items == 2 and basket.total_quantity == 3
    assert basket.item_names == {"milk", "bread"} and not basket.is_empty
    assert Basket(2, "1_2015-01-02", 1, date(2015, 1, 2)).is_empty


def test_query_result_helpers():
    result = QueryResult("SELECT 1", ("a", "b"), ((1, 2),))
    assert result.as_dicts() == [{"a": 1, "b": 2}]
    assert result.to_dataframe().shape == (1, 2)
    assert QueryResult("SELECT 1", ("a",), ()).is_empty
