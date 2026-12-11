"""Predefined, parameterised SQL queries (FR-19).

Each query is fixed SQL text with named ``:placeholders``. Callers may supply
only the parameters listed for that query; values are type-checked and
range-checked here and then bound by sqlite3, never pasted into the SQL.
Queries read the privacy-safe views, so results show ``member_key`` rather
than member numbers.

Analysis scope: cleaned data only. Every analytical query starts from
``basket_items`` (the cleaned, de-duplicated lines written by the import or
by validated edits) and inner-joins outwards, so empty baskets, catalogue
items nobody bought and members without baskets never enter a count, a share
or a denominator. Raw CSV rows, rejected rows and the data-quality views are
reported separately (``data_quality``, ``rejection_summary``, ``data_provenance``).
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
        "Headline counts (cleaned data: baskets with at least one line)",
        """
        WITH clean_lines AS (
            SELECT bi.basket_item_id, bi.transaction_id, bi.item_id, bi.quantity,
                   t.member_id, t.purchase_date
            FROM basket_items bi
            JOIN transactions t ON t.transaction_id = bi.transaction_id
        )
        SELECT COUNT(DISTINCT member_id)        AS member_count,
               COUNT(DISTINCT item_id)          AS item_count,
               COUNT(DISTINCT transaction_id)   AS basket_count,
               COUNT(*)                         AS line_count,
               COALESCE(SUM(quantity), 0)       AS unit_count,
               MIN(purchase_date)               AS first_purchase_date,
               MAX(purchase_date)               AS last_purchase_date
        FROM clean_lines
        """,
    ),
    "top_items": QuerySpec(
        "Most frequently purchased items (by baskets containing the item)",
        """
        WITH clean_lines AS (
            SELECT bi.basket_item_id, bi.transaction_id, bi.item_id, bi.quantity,
                   t.member_id, t.purchase_date
            FROM basket_items bi
            JOIN transactions t ON t.transaction_id = bi.transaction_id
        ),
        basket_total AS (SELECT COUNT(DISTINCT transaction_id) AS n FROM basket_items),
            popularity AS (
                SELECT i.item_name, c.category_name,
                       COUNT(*)                         AS basket_count,
                       SUM(l.quantity)                  AS total_quantity,
                       COUNT(DISTINCT l.member_id)      AS member_count,
                       ROUND(100.0 * COUNT(*) / bt.n, 3) AS basket_share_pct
                FROM clean_lines l
                JOIN items i ON i.item_id = l.item_id
                JOIN categories c ON c.category_id = i.category_id
                CROSS JOIN basket_total bt
                GROUP BY i.item_id
            )
        SELECT item_name, category_name, basket_count, total_quantity, member_count,
               basket_share_pct
        FROM popularity
        ORDER BY basket_count DESC, item_name
        LIMIT :limit
        """,
        {"limit": _LIMIT},
    ),
    "least_items": QuerySpec(
        "Least frequently purchased items",
        """
        WITH clean_lines AS (
            SELECT bi.basket_item_id, bi.transaction_id, bi.item_id, bi.quantity,
                   t.member_id, t.purchase_date
            FROM basket_items bi
            JOIN transactions t ON t.transaction_id = bi.transaction_id
        ),
        basket_total AS (SELECT COUNT(DISTINCT transaction_id) AS n FROM basket_items),
            popularity AS (
                SELECT i.item_name, c.category_name,
                       COUNT(*)                         AS basket_count,
                       SUM(l.quantity)                  AS total_quantity,
                       COUNT(DISTINCT l.member_id)      AS member_count,
                       ROUND(100.0 * COUNT(*) / bt.n, 3) AS basket_share_pct
                FROM clean_lines l
                JOIN items i ON i.item_id = l.item_id
                JOIN categories c ON c.category_id = i.category_id
                CROSS JOIN basket_total bt
                GROUP BY i.item_id
            )
        SELECT item_name, basket_count, total_quantity, member_count, basket_share_pct
        FROM popularity
        ORDER BY basket_count ASC, item_name
        LIMIT :limit
        """,
        {"limit": _LIMIT},
    ),
    "category_popularity": QuerySpec(
        "Baskets and units per product category",
        """
        WITH basket_total AS (SELECT COUNT(DISTINCT transaction_id) AS n FROM basket_items),
            bought AS (
                SELECT i.category_id,
                       COUNT(DISTINCT bi.item_id)        AS item_count,
                       COUNT(DISTINCT bi.transaction_id) AS basket_count,
                       SUM(bi.quantity)                  AS total_quantity
                FROM basket_items bi
                JOIN items i ON i.item_id = bi.item_id
                GROUP BY i.category_id
            )
        SELECT c.category_name, c.category_group,
               COALESCE(b.item_count, 0)      AS item_count,
               COALESCE(b.basket_count, 0)    AS basket_count,
               COALESCE(b.total_quantity, 0)  AS total_quantity,
               ROUND(100.0 * COALESCE(b.basket_count, 0) / NULLIF(bt.n, 0), 3)
                                              AS basket_share_pct
        FROM categories c
        LEFT JOIN bought b ON b.category_id = c.category_id
        CROSS JOIN basket_total bt
        ORDER BY basket_count DESC, c.category_name
        """,
    ),
    "weekday_activity": QuerySpec(
        "Baskets per day of the week",
        """
        SELECT cal.day_name, cal.is_weekend,
               COUNT(DISTINCT t.purchase_date)   AS days_with_baskets,
               COUNT(DISTINCT t.transaction_id)  AS basket_count,
               ROUND(1.0 * COUNT(DISTINCT t.transaction_id)
                     / COUNT(DISTINCT t.purchase_date), 2) AS baskets_per_day,
               COUNT(*)                          AS line_count
        FROM basket_items bi
        JOIN transactions t ON t.transaction_id = bi.transaction_id
        JOIN calendar_dates cal ON cal.calendar_date = t.purchase_date
        GROUP BY cal.day_of_week
        ORDER BY cal.day_of_week
        """,
    ),
    "most_active_members": QuerySpec(
        "Most active members (pseudonymised)",
        """
        WITH clean_lines AS (
            SELECT bi.basket_item_id, bi.transaction_id, bi.item_id, bi.quantity,
                   t.member_id, t.purchase_date
            FROM basket_items bi
            JOIN transactions t ON t.transaction_id = bi.transaction_id
        )
        SELECT m.member_key,
               COUNT(DISTINCT l.transaction_id)  AS basket_count,
               COUNT(*)                          AS line_count,
               SUM(l.quantity)                   AS total_quantity,
               COUNT(DISTINCT l.item_id)         AS distinct_items,
               MIN(l.purchase_date)              AS first_purchase,
               MAX(l.purchase_date)              AS last_purchase
        FROM clean_lines l
        JOIN members m ON m.member_id = l.member_id
        GROUP BY l.member_id
        ORDER BY basket_count DESC, line_count DESC, m.member_key
        LIMIT :limit
        """,
        {"limit": _LIMIT},
    ),
    "largest_baskets": QuerySpec(
        "Baskets with the most distinct items",
        """
        SELECT transaction_id, member_key, purchase_date, distinct_items, total_quantity
        FROM v_basket_summary
        WHERE distinct_items > 0
        ORDER BY distinct_items DESC, transaction_id
        LIMIT :limit
        """,
        {"limit": _LIMIT},
    ),
    "monthly_activity": QuerySpec(
        "Baskets, members and lines per month",
        """
        WITH clean_lines AS (
            SELECT bi.basket_item_id, bi.transaction_id, bi.item_id, bi.quantity,
                   t.member_id, t.purchase_date
            FROM basket_items bi
            JOIN transactions t ON t.transaction_id = bi.transaction_id
        )
        SELECT strftime('%Y-%m', purchase_date) AS purchase_year_month,
               COUNT(DISTINCT transaction_id)  AS basket_count,
               COUNT(DISTINCT member_id)       AS member_count,
               COUNT(*)                        AS line_count,
               SUM(quantity)                   AS total_quantity
        FROM clean_lines
        GROUP BY purchase_year_month
        ORDER BY purchase_year_month
        """,
    ),
    "daily_activity": QuerySpec(
        "Baskets per day in a date range",
        """
        WITH clean_lines AS (
            SELECT bi.basket_item_id, bi.transaction_id, bi.item_id, bi.quantity,
                   t.member_id, t.purchase_date
            FROM basket_items bi
            JOIN transactions t ON t.transaction_id = bi.transaction_id
        )
        SELECT purchase_date,
               COUNT(DISTINCT transaction_id)  AS basket_count,
               COUNT(DISTINCT member_id)       AS member_count,
               COUNT(*)                        AS line_count,
               SUM(quantity)                   AS total_quantity
        FROM clean_lines
        WHERE purchase_date BETWEEN :date_from AND :date_to
        GROUP BY purchase_date
        ORDER BY purchase_date
        """,
        {"date_from": Param(date, date(2000, 1, 1)), "date_to": Param(date, date(2100, 1, 1))},
    ),
    "basket_size_distribution": QuerySpec(
        "Number of baskets by distinct items per basket",
        """
        SELECT basket_size, basket_count FROM v_basket_size_distribution
        WHERE basket_size > 0
        ORDER BY basket_size
        """,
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
        WITH basket_total AS (SELECT COUNT(DISTINCT transaction_id) AS n FROM basket_items),
            item_baskets AS (
                SELECT item_id, COUNT(*) AS n FROM basket_items GROUP BY item_id
            ),
            pairs AS (
                SELECT a.item_id AS item_a_id, b.item_id AS item_b_id, COUNT(*) AS pair_count
                FROM basket_items a
                JOIN basket_items b
                  ON b.transaction_id = a.transaction_id AND b.item_id > a.item_id
                GROUP BY a.item_id, b.item_id
                HAVING COUNT(*) >= :min_count
            )
        SELECT ia.item_name                                         AS item_a,
               ib.item_name                                         AS item_b,
               p.pair_count,
               ROUND(1.0 * p.pair_count / bt.n, 6)                  AS support,
               ROUND(1.0 * p.pair_count / sa.n, 6)                  AS confidence_a_to_b,
               ROUND(1.0 * p.pair_count / sb.n, 6)                  AS confidence_b_to_a,
               ROUND((1.0 * p.pair_count * bt.n) / (1.0 * sa.n * sb.n), 6) AS lift
        FROM pairs p
        CROSS JOIN basket_total bt
        JOIN item_baskets sa ON sa.item_id = p.item_a_id
        JOIN item_baskets sb ON sb.item_id = p.item_b_id
        JOIN items ia ON ia.item_id = p.item_a_id
        JOIN items ib ON ib.item_id = p.item_b_id
        ORDER BY p.pair_count DESC, lift DESC, item_a, item_b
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
    "data_provenance": QuerySpec(
        "How the analysed data was produced: the last successful import and its cleaning",
        """
        SELECT run_id, source_name, rows_read, rows_rejected, duplicates_collapsed,
               names_standardised, members_loaded, items_loaded, baskets_loaded,
               lines_loaded, finished_at
        FROM import_runs
        WHERE status = 'succeeded'
        ORDER BY run_id DESC
        LIMIT 1
        """,
    ),
}
