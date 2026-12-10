"""Predefined, parameterised SQL queries (FR-19).

Each query is fixed SQL text with named ``:placeholders``. Callers may supply
only the parameters listed for that query; values are type-checked and
range-checked here and then bound by sqlite3, never pasted into the SQL.
Queries read the privacy-safe views, so results show ``member_key`` rather
than member numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class Param:
    kind: type
    default: object = None
    minimum: int | None = None
    maximum: int | None = None
    max_length: int = 100
    pattern: str | None = None  # full-match regular expression for text values


@dataclass(frozen=True)
class QuerySpec:
    title: str
    sql: str
    params: dict[str, Param] = field(default_factory=dict)


_LIMIT = Param(int, 10, 1, 1000)

CATALOGUE: dict[str, QuerySpec] = {
    "summary_counts": QuerySpec(
        "Headline counts",
        "SELECT * FROM v_summary_counts",
    ),
    "top_items": QuerySpec(
        "Most frequently purchased items (by baskets containing the item)",
        """
        SELECT item_name, category_name, basket_count, total_quantity, member_count,
               basket_share_pct
        FROM v_item_popularity
        WHERE basket_count > 0
        ORDER BY basket_count DESC, item_name
        LIMIT :limit
        """,
        {"limit": _LIMIT},
    ),
    "least_items": QuerySpec(
        "Least frequently purchased items",
        """
        SELECT item_name, basket_count, total_quantity, member_count, basket_share_pct
        FROM v_item_popularity
        WHERE basket_count > 0
        ORDER BY basket_count ASC, item_name
        LIMIT :limit
        """,
        {"limit": _LIMIT},
    ),
    "category_popularity": QuerySpec(
        "Baskets and units per product category",
        """
        SELECT category_name, category_group, item_count, basket_count, total_quantity,
               basket_share_pct
        FROM v_category_popularity
        ORDER BY basket_count DESC, category_name
        """,
    ),
    "weekday_activity": QuerySpec(
        "Baskets per day of the week",
        """
        SELECT day_name, is_weekend, days_with_baskets, basket_count, baskets_per_day, line_count
        FROM v_weekday_activity
        ORDER BY day_of_week
        """,
    ),
    "most_active_members": QuerySpec(
        "Most active members (pseudonymised)",
        """
        SELECT member_key, basket_count, line_count, total_quantity, distinct_items,
               first_purchase, last_purchase
        FROM v_member_activity
        ORDER BY basket_count DESC, line_count DESC, member_key
        LIMIT :limit
        """,
        {"limit": _LIMIT},
    ),
    "largest_baskets": QuerySpec(
        "Baskets with the most distinct items",
        """
        SELECT transaction_id, member_key, purchase_date, distinct_items, total_quantity
        FROM v_basket_summary
        ORDER BY distinct_items DESC, transaction_id
        LIMIT :limit
        """,
        {"limit": _LIMIT},
    ),
    "monthly_activity": QuerySpec(
        "Baskets, members and lines per month",
        "SELECT * FROM v_monthly_activity ORDER BY purchase_year_month",
    ),
    "daily_activity": QuerySpec(
        "Baskets per day in a date range",
        """
        SELECT * FROM v_daily_activity
        WHERE purchase_date BETWEEN :date_from AND :date_to
        ORDER BY purchase_date
        """,
        {"date_from": Param(date, date(2000, 1, 1)), "date_to": Param(date, date(2100, 1, 1))},
    ),
    "basket_size_distribution": QuerySpec(
        "Number of baskets by distinct items per basket",
        "SELECT * FROM v_basket_size_distribution ORDER BY basket_size",
    ),
    "basket_size_stats": QuerySpec(
        "Mean, median, minimum and maximum basket size",
        """
        WITH sizes AS (
            SELECT distinct_items AS size,
                   ROW_NUMBER() OVER (ORDER BY distinct_items) AS rn,
                   COUNT(*) OVER () AS n
            FROM v_basket_summary
            WHERE distinct_items > 0
        )
        SELECT COUNT(*) AS baskets,
               ROUND(AVG(size), 3) AS mean_size,
               (SELECT AVG(size) FROM sizes
                 WHERE rn IN ((n + 1) / 2, (n + 2) / 2)) AS median_size,
               MIN(size) AS min_size,
               MAX(size) AS max_size
        FROM sizes
        """,
    ),
    "top_item_pairs": QuerySpec(
        "Item pairs bought together, with support, confidence and lift",
        """
        SELECT item_a, item_b, pair_count, support, confidence_a_to_b, confidence_b_to_a, lift
        FROM v_item_pairs
        WHERE pair_count >= :min_count
        ORDER BY pair_count DESC, lift DESC, item_a, item_b
        LIMIT :limit
        """,
        {"min_count": Param(int, 1, 1, 1_000_000), "limit": _LIMIT},
    ),
    "also_bought": QuerySpec(
        "Customers who bought this item also bought...",
        """
        WITH target AS (SELECT item_id FROM items WHERE item_key = lower(:item_name)),
             target_baskets AS (
                 SELECT bi.transaction_id FROM basket_items bi
                 WHERE bi.item_id = (SELECT item_id FROM target)
             )
        SELECT i.item_name,
               COUNT(*) AS together_count,
               ROUND(1.0 * COUNT(*) / (SELECT COUNT(*) FROM target_baskets), 6) AS confidence
        FROM basket_items bi
        JOIN target_baskets tb ON tb.transaction_id = bi.transaction_id
        JOIN items i ON i.item_id = bi.item_id
        WHERE bi.item_id <> (SELECT item_id FROM target)
        GROUP BY i.item_id
        ORDER BY together_count DESC, i.item_name
        LIMIT :limit
        """,
        {"item_name": Param(str, None), "limit": _LIMIT},
    ),
    "repeat_purchases": QuerySpec(
        "Items with the highest repeat-purchase rate",
        """
        SELECT item_name, buyer_count, repeat_buyer_count, repeat_rate_pct
        FROM v_repeat_purchases
        WHERE buyer_count >= :min_buyers
        ORDER BY repeat_rate_pct DESC, buyer_count DESC, item_name
        LIMIT :limit
        """,
        {"min_buyers": Param(int, 10, 1, 1_000_000), "limit": _LIMIT},
    ),
    "item_month_public": QuerySpec(
        "Item counts for one month, with small groups suppressed",
        """
        SELECT item_name, basket_count, member_count, is_suppressed
        FROM v_item_monthly_public
        WHERE purchase_year_month = :year_month
        ORDER BY is_suppressed, basket_count DESC, item_name
        """,
        {"year_month": Param(str, None, max_length=7, pattern=r"\d{4}-(0[1-9]|1[0-2])")},
    ),
    "data_quality": QuerySpec(
        "Data quality checks (all zero after a clean import)",
        "SELECT * FROM v_data_quality",
    ),
    "rejection_summary": QuerySpec(
        "Rows rejected by the last import, by reason",
        """
        SELECT reason_code, description, row_count
        FROM v_rejection_summary
        WHERE run_id = (SELECT MAX(run_id) FROM import_runs WHERE status = 'succeeded')
        ORDER BY row_count DESC
        """,
    ),
}
