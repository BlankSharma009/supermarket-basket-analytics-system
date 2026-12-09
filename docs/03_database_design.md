# Database and Data Layer Design

This document describes the SQLite database and the Python data layer that
loads, cleans, stores and queries the basket data. It covers requirements
FR-01 to FR-19 and NFR-02, NFR-03, NFR-05, NFR-06 and NFR-13 from
[01_requirements.md](01_requirements.md), and it implements the lower two
layers of [02_architecture.md](02_architecture.md).

The source of truth is
[`src/basket_analytics/database/schema.sql`](../src/basket_analytics/database/schema.sql).
Every statement in this document can be checked against that file and against
the tests in `tests/integration/`.

## Schema version

- Current schema version: `PRAGMA user_version = 1`.
- `DatabaseManager.create_schema()` runs `schema.sql` once, inside a single
  `BEGIN IMMEDIATE ... COMMIT`, so a half-created database cannot exist.
- On an existing file it checks the version and that every core table is
  present. An unknown version, a missing table, or a database that holds
  someone else's tables raises `SchemaError` instead of guessing.
- A future schema change will add a `migrations/v1_to_v2.sql` step and bump
  `user_version`, following the pattern used in the student booking system.

## Entity relationship diagram

![Entity relationship diagram](images/er_diagram.png)

The image is rendered from [images/er_diagram.mmd](images/er_diagram.mmd)
with Mermaid. The same source is below, and GitHub renders it directly.
Column types are SQLite storage classes. Dates and timestamps are ISO-8601
`TEXT`, which is how SQLite's own date functions expect them. `PK`, `FK` and
`UK` mark primary, foreign and unique keys. Notes in quotes give `NOT NULL`
and the main `CHECK` rule for each column.

```mermaid
erDiagram
    CATEGORIES ||--o{ ITEMS : "categorises"
    ITEMS ||--o{ ITEM_ALIASES : "is also called"
    ITEMS ||--o{ BASKET_ITEMS : "appears in"
    MEMBERS ||--o{ TRANSACTIONS : "makes"
    CALENDAR_DATES ||--o{ TRANSACTIONS : "dates"
    TRANSACTIONS ||--o{ BASKET_ITEMS : "contains"
    IMPORT_RUNS |o--o{ TRANSACTIONS : "created"
    IMPORT_RUNS |o--o{ BASKET_ITEMS : "created"
    IMPORT_RUNS ||--o{ REJECTED_ROWS : "rejected"
    REJECTION_REASONS ||--o{ REJECTED_ROWS : "explains"

    MEMBERS {
        INTEGER member_id PK
        INTEGER member_number UK "NOT NULL, > 0, immutable"
        TEXT member_key UK "NOT NULL, HMAC pseudonym"
        TEXT created_at "NOT NULL, UTC"
        TEXT updated_at "NOT NULL, set by trigger"
        INTEGER row_version "NOT NULL, >= 1"
    }
    CATEGORIES {
        INTEGER category_id PK
        TEXT category_name UK "NOT NULL, 1-60 chars"
        TEXT category_group "NOT NULL, 7 allowed values"
    }
    ITEMS {
        INTEGER item_id PK
        TEXT item_name "NOT NULL, 1-100 chars, trimmed"
        TEXT item_key UK "NOT NULL, lower(item_name)"
        INTEGER category_id FK "NOT NULL, default 1"
        TEXT created_at "NOT NULL"
        TEXT updated_at "NOT NULL"
        INTEGER row_version "NOT NULL, >= 1"
    }
    ITEM_ALIASES {
        INTEGER alias_id PK
        INTEGER item_id FK "NOT NULL"
        TEXT alias_name "NOT NULL, 1-100 chars"
        TEXT alias_key UK "NOT NULL, lower(alias_name)"
        TEXT created_at "NOT NULL"
    }
    CALENDAR_DATES {
        TEXT calendar_date PK "YYYY-MM-DD"
        INTEGER year "NOT NULL"
        INTEGER quarter "NOT NULL, 1-4"
        INTEGER month "NOT NULL, 1-12"
        TEXT month_name "NOT NULL, Jan-Dec"
        INTEGER day_of_month "NOT NULL"
        INTEGER day_of_week "NOT NULL, 0 = Mon"
        TEXT day_name "NOT NULL, Mon-Sun"
        INTEGER week_of_year "NOT NULL"
        INTEGER is_weekend "NOT NULL, 0 or 1"
    }
    TRANSACTIONS {
        INTEGER transaction_id PK
        TEXT basket_code UK "NOT NULL, member_date"
        INTEGER member_id FK "NOT NULL, UK with date"
        TEXT purchase_date FK "NOT NULL, UK with member"
        TEXT entry_source "NOT NULL, import or manual"
        INTEGER import_run_id FK "NULL when manual"
        TEXT created_at "NOT NULL"
        TEXT updated_at "NOT NULL"
        INTEGER row_version "NOT NULL, >= 1"
    }
    BASKET_ITEMS {
        INTEGER basket_item_id PK
        INTEGER transaction_id FK "NOT NULL, UK with item"
        INTEGER item_id FK "NOT NULL, UK with basket"
        INTEGER quantity "NOT NULL, 1-999"
        TEXT entry_source "NOT NULL, import or manual"
        INTEGER import_run_id FK "NULL when manual"
        TEXT created_at "NOT NULL"
        TEXT updated_at "NOT NULL"
        INTEGER row_version "NOT NULL, >= 1"
    }
    IMPORT_RUNS {
        INTEGER run_id PK
        TEXT source_name "NOT NULL, file name only"
        TEXT source_sha256 "NOT NULL, 64 hex"
        TEXT status "NOT NULL, running/succeeded/failed"
        INTEGER rows_read "NOT NULL, >= 0"
        INTEGER rows_rejected "NOT NULL, >= 0"
        INTEGER duplicates_collapsed "NOT NULL, >= 0"
        INTEGER names_standardised "NOT NULL, >= 0"
        INTEGER members_loaded "NOT NULL, >= 0"
        INTEGER items_loaded "NOT NULL, >= 0"
        INTEGER baskets_loaded "NOT NULL, >= 0"
        INTEGER lines_loaded "NOT NULL, >= 0"
        TEXT error_message "required if failed"
        TEXT started_at "NOT NULL"
        TEXT finished_at "NULL while running"
    }
    REJECTED_ROWS {
        INTEGER rejected_row_id PK
        INTEGER run_id FK "NOT NULL"
        INTEGER source_row_number "NOT NULL, >= 2"
        TEXT reason_code FK "NOT NULL"
        TEXT raw_member "max 100 chars"
        TEXT raw_date "max 100 chars"
        TEXT raw_item "max 100 chars"
    }
    REJECTION_REASONS {
        TEXT reason_code PK "snake_case"
        TEXT description "NOT NULL"
    }
    AUDIT_LOG {
        INTEGER audit_id PK
        TEXT table_name "NOT NULL, audited table"
        TEXT action "NOT NULL, INSERT/UPDATE/DELETE"
        INTEGER record_id "NOT NULL, row id in table_name"
        TEXT details "NOT NULL, JSON, no member numbers"
        TEXT changed_at "NOT NULL"
    }
    APP_SETTINGS {
        INTEGER setting_id PK "always 1"
        INTEGER min_group_size "NOT NULL, 1-1000"
        INTEGER audit_enabled "NOT NULL, 0 or 1"
        TEXT pseudonym_key_fingerprint "16 hex, key not stored"
        TEXT min_purchase_date "NOT NULL"
        TEXT updated_at "NOT NULL"
    }
```

### Relationships

Every relationship is a real `FOREIGN KEY` in `schema.sql`, and
`test_schema_relationships.py` checks that the list below matches the
database exactly and that every foreign key column has an index.

| Parent (one) | Child (many) | Foreign key | Cardinality | On delete |
|---|---|---|---|---|
| `categories` | `items` | `items.category_id` | exactly one category per item; a category has 0..n items | RESTRICT |
| `items` | `item_aliases` | `item_aliases.item_id` | an item has 0..n aliases | CASCADE |
| `items` | `basket_items` | `basket_items.item_id` | an item is in 0..n basket lines | RESTRICT |
| `members` | `transactions` | `transactions.member_id` | a member has 0..n baskets, at most one per date | RESTRICT |
| `calendar_dates` | `transactions` | `transactions.purchase_date` | a date has 0..n baskets | RESTRICT |
| `transactions` | `basket_items` | `basket_items.transaction_id` | a basket has 0..n lines (empty baskets are allowed while being built) | CASCADE |
| `import_runs` | `transactions` | `transactions.import_run_id` | 0..1: NULL for manual baskets | RESTRICT |
| `import_runs` | `basket_items` | `basket_items.import_run_id` | 0..1: NULL for manual lines | RESTRICT |
| `import_runs` | `rejected_rows` | `rejected_rows.run_id` | a run has 0..n rejected rows | CASCADE |
| `rejection_reasons` | `rejected_rows` | `rejected_rows.reason_code` | a reason explains 0..n rows | RESTRICT |

`members` to `items` is many-to-many, resolved through `transactions` and
`basket_items`: `basket_items` is the associative entity with its own
attribute, `quantity`.

`audit_log` and `app_settings` have no foreign keys on purpose. The audit log
must keep the history of rows that have since been deleted, so `record_id`
cannot reference them, and `table_name` says which table it belongs to.
`app_settings` is a single configuration row.

## Tables

There are 12 tables in four groups.

| Group | Table | Purpose | Key rules |
|---|---|---|---|
| Core | `members` | One row per loyalty-card member (3,898). | `member_number` is a positive integer and never changes; `member_key` is the keyed pseudonym used outside the system. |
| Core | `items` | The product catalogue (167 items after cleaning). | `item_key = lower(item_name)` is unique, so `cream cheese` and `Cream Cheese ` cannot both exist. Every item has a category. |
| Core | `transactions` | One row per basket: one member on one date (14,963). | `UNIQUE (member_id, purchase_date)`; `basket_code` must equal `<member_number>_<purchase_date>`; records whether it was imported or typed in. |
| Core | `basket_items` | One row per item in a basket (38,006). | `UNIQUE (transaction_id, item_id)`; `quantity` holds collapsed duplicate rows and is 1 to 999. |
| Reference | `categories` | 18 product categories in 7 groups, so analysis can work above item level. | Seeded in `schema.sql`; row 1, "Uncategorised", is the protected fallback. |
| Reference | `item_aliases` | Other names for an item, such as "yoghurt" for "yogurt". | An alias can never equal an item name, so a typed name always means one item. |
| Reference | `calendar_dates` | Date dimension: year, quarter, month, weekday, week, weekend flag (728 dates). | Filled by trigger; each attribute is tied to the date by a `CHECK`; read-only. |
| Reference | `rejection_reasons` | The seven reasons a source row can be rejected. | Lookup table so the cleaning report groups consistently. |
| Provenance | `import_runs` | One row per import attempt, including failed ones. | Status moves only from `running` to a final state; runs cannot be deleted. |
| Provenance | `rejected_rows` | Source rows the cleaner refused, with the reason and row number. | Linked to its run and reason. |
| Governance | `audit_log` | Append-only history of every insert, update and delete. | Written only by triggers; updates and deletes are blocked. |
| Governance | `app_settings` | Database-level settings, exactly one row. | Changes are always audited. |

### Why these tables, and why not others

The first design had the four core tables only. Reviewing it against the
scenarios the system must handle added four tables and two provenance
columns:

| Scenario | Problem with four tables | Change |
|---|---|---|
| "Which kinds of product sell together?" "Is fresh food bought on weekdays?" | 167 items are too many to compare; there was no grouping. | `categories` (with `category_group`) and `items.category_id`. The mapping is hand-written and is an assumption, so it lives in reviewed code and can be changed per item with `set_item_category()`. |
| A user types "yoghurt" or "UHT milk" for an item that exists as "yogurt" or "UHT-milk". | A near-duplicate item would be created and split the statistics. | `item_aliases`, used by both CRUD and import. |
| Weekday, weekend, quarter and week analysis. | Every query had to repeat `strftime` logic. | `calendar_dates`, a standard date dimension, filled automatically. |
| "Was this basket imported or typed in, and by which import?" | No lineage; a manual correction looked like source data. | `entry_source` and `import_run_id` on `transactions` and `basket_items`, linked to `import_runs`. |

Tables considered and **not** added:

| Candidate | Why not |
|---|---|
| `users` and `roles` | The requirements describe one local analyst with no login (02_architecture, physical view). A users table with no authentication would only look like access control. The audit log is ready for it: an `actor_user_id` column can be added when authentication exists. |
| `stores` / `locations` | The dataset has no store field; a table would hold one invented row. |
| `prices`, `promotions`, `payments` | No price or payment data exists; inventing it would mislead the analysis. |
| Member demographics | Not in the data, and collecting it would go against data minimisation. |
| A separate `item_pairs` table | Pair statistics change with every edit; a view (`v_item_pairs`) is always correct, and the full file takes about 0.03 s to compute. |

## Normalisation

The source file is one wide table of `(Member_number, Date, itemDescription)`.
Storing it as is would repeat each item name tens of thousands of times and
give no place for basket-level facts. The schema is in third normal form:

- **1NF:** every column holds one value; a basket's items are rows in
  `basket_items`, not a list in one cell.
- **2NF:** `basket_items` has a single-column key, and its natural key
  `(transaction_id, item_id)` determines `quantity` only.
- **3NF:** the item's name depends on `item_id` alone (in `items`); the
  member's pseudonym depends on `member_id` alone (in `members`); a
  category's group depends on `category_id` alone (in `categories`).

The calendar's derived columns (`year`, `day_name`, ...) are functionally
dependent on `calendar_date`. Storing them is the usual star-schema choice
for a date dimension; the `CHECK` constraints make them impossible to get
wrong, so the redundancy cannot cause update anomalies.

`basket_code` is a deliberate, controlled redundancy: it can be derived from
the member and date, but the requirements use it as the human-readable basket
identifier (FR-08). Two triggers keep it consistent, and `v_data_quality`
counts any row where it is not.

## Integrity rules

### Constraints

- Primary keys on every table, and foreign keys on every reference.
- `ON DELETE CASCADE` from `transactions` to `basket_items`: deleting a basket
  deletes its lines (FR-17).
- `ON DELETE CASCADE` from `items` to `item_aliases` and from `import_runs`
  to `rejected_rows`.
- `ON DELETE RESTRICT` everywhere else: an item, member, category, date or
  import run that is still referenced cannot be deleted by mistake.
- `CHECK` constraints on formats and ranges: ISO dates that are real calendar
  dates (`date(x) = x` rejects `2015-02-30`), positive member numbers stored
  as integers (`typeof(...) = 'integer'`), quantities from 1 to 999, the
  pseudonym format, item name cleanliness, and enumerated status values.
- `UNIQUE` constraints on the natural keys listed in the table above.

### Triggers

| Group | Triggers | Rule |
|---|---|---|
| Reference data | `transactions_fill_calendar_insert/update` | Creates the calendar row for each new basket date. |
| Reference data | `calendar_dates_immutable`, `categories_fallback_protected_delete/update` | Calendar rows never change; "Uncategorised" cannot be removed or renamed. |
| Reference data | `item_aliases_not_an_item_insert/update`, `items_not_an_alias_insert/update` | An alias and an item can never share a name. |
| Identity | `members_identity_immutable` | A member's number and pseudonym cannot be edited. |
| Consistency | `transactions_basket_code_insert/update` | `basket_code` always equals member number + date. |
| Date range | `transactions_date_in_range_insert/update` | No future dates and nothing before `app_settings.min_purchase_date`. (`date('now')` is not allowed in a `CHECK`, so this has to be a trigger.) |
| Line rules | `basket_items_basket_immutable`, `basket_items_requires_basket` | A line cannot jump to another basket; a line cannot be added to a missing basket or item even if foreign keys were switched off on that connection. |
| Provenance | `transactions_provenance_immutable`, `basket_items_provenance_immutable`, `import_runs_no_delete`, `import_runs_status_transition` | Where a row came from is fixed; import history is permanent; a finished run cannot be reopened. |
| Optimistic locking | `*_version_check` (4) | Any update of a business column must raise `row_version` by exactly one. |
| Timestamps | `*_touch_updated_at` (5), `basket_items_touch_basket_insert/delete` | `updated_at` is set by the database; adding or removing a line also bumps the basket's version. |
| Audit | `audit_*` (17) | Every insert, update and delete on members, items, aliases, categories, baskets, lines and settings is written to `audit_log` as JSON. |
| Audit protection | `audit_log_no_update`, `audit_log_no_delete` | The audit log is append-only. |
| Privacy | `app_settings_pseudonym_key_locked` | The pseudonym key cannot be swapped while members exist. |

There are 51 triggers in total. Each one raises a short code such as
`basket_code_mismatch`, and `database/errors.py` turns that code into a typed
exception with a plain-English message for the user.

### Indexes

Primary keys and `UNIQUE` constraints already index member number, member
key, item key, alias key, category name, calendar date, basket code,
`(member_id, purchase_date)` and `(transaction_id, item_id)`. Ten more
indexes cover the remaining foreign keys and common filters, so no join or
`ON DELETE` check has to scan a whole table:

| Index | Used by |
|---|---|
| `idx_transactions_purchase_date` | date, month, year and range filters; daily and monthly trends |
| `idx_basket_items_item (item_id, transaction_id)` | item popularity, item pairs, "also bought" |
| `idx_items_name (item_name COLLATE NOCASE)` | item sorting and search |
| `idx_rejected_rows_reason` | the cleaning report |
| `idx_audit_log_record` | history of one record |
| `idx_items_category`, `idx_item_aliases_item` | category analysis, alias lookups, cascades |
| `idx_transactions_import_run`, `idx_basket_items_import_run` | lineage ("what did import 3 load?") |
| `idx_rejected_rows_reason_code` | the `rejection_reasons` foreign key |

## Views

| View | Exposes member numbers? | Purpose |
|---|---|---|
| `v_basket_lines` | yes (internal) | One row per line with year, month, weekday, item and category; base of the search screen. |
| `v_basket_summary` | yes (internal) | One row per basket with distinct items and total quantity, including empty baskets. |
| `v_basket_lines_pseudonymised` | no | Lines keyed by `member_key`, for exports and ML features. |
| `v_item_popularity` | no | Baskets, units and members per item, with its category (FR-21). |
| `v_category_popularity` | no | Items, baskets and units per category. |
| `v_weekday_activity` | no | Baskets per weekday, from the calendar. |
| `v_member_activity` | no | Baskets, lines and items per `member_key` (FR-22). |
| `v_daily_activity`, `v_monthly_activity` | no | Activity over time (FR-23). |
| `v_basket_size_distribution` | no | Baskets by size (FR-24). |
| `v_item_pairs` | no | Pair count, support, confidence both ways, and lift (FR-25). |
| `v_repeat_purchases` | no | Buyers and repeat buyers per item (FR-27). |
| `v_item_monthly_public` | no | Monthly item counts with small-cell suppression. |
| `v_summary_counts` | no | Headline counts (FR-20). |
| `v_empty_baskets`, `v_unused_items`, `v_members_without_baskets`, `v_data_quality` | no | Data quality checks; all zero after a clean import except `uncategorised_items` (1: "organic products", which spans every aisle). |
| `v_rejection_summary` | no | Rejected rows per run and reason (FR-09). |

`basket_count` in `v_item_popularity` counts presence in a basket and
`total_quantity` counts units, so the duplicate-collapse rule (FR-07) does not
distort either measure.

## Data privacy

The dataset holds no names, addresses or payment data, but member numbers are
loyalty-card identifiers and purchase histories can reveal health, religion
or family circumstances. The data layer therefore treats member numbers as
personal data (UK GDPR Article 4) and applies data protection by design
(Article 25):

1. **Pseudonymisation.** Each member gets a `member_key` made with
   HMAC-SHA256 and a secret key. The key lives in
   `data/processed/pseudonym.key` (created with owner-only permissions,
   ignored by Git) or the `BASKET_PSEUDONYM_KEY` environment variable; it is
   never stored in the database. Only a fingerprint is stored, and a trigger
   stops the key being swapped while members exist, so keys cannot silently
   stop matching.
2. **Privacy-safe views.** Every analytics view and every predefined query
   shows `member_key`, never `member_number` or `basket_code` (which contains
   the member number). `filter_lines(..., pseudonymise=True)` gives the same
   for exports.
3. **Small-cell suppression.** `v_item_monthly_public` hides any item-month
   bought by fewer than `min_group_size` (default 5) distinct members, so a
   rare purchase cannot single anyone out. In January 2015 this hides 62 of
   137 item cells.
4. **Free-form SQL cannot see identifiers.** The read-only SQL screen uses an
   SQLite authorizer that returns `NULL` for `members.member_number`,
   `transactions.basket_code` and the raw rejected values, including when they
   are read through a view.
5. **Audit without identifiers.** Audit records name members by `member_key`.
6. **Right to erasure.** `erase_member()` removes a member, their baskets and
   lines in one transaction. `PRAGMA secure_delete = ON` overwrites the freed
   pages.
7. **Data minimisation.** The loader keeps only the three required columns,
   so an unexpected extra column (for example an email address) never reaches
   the database. `import_runs` stores the file's base name and hash, not its
   full path.
8. **Logs.** A logging filter removes member numbers, basket codes and
   absolute paths from every log line.
9. **Nothing personal in Git.** The dataset, database, key and logs are all in
   `.gitignore`.

## SQL injection protection

| Defence | Where |
|---|---|
| Every value is bound with `?` or `:name` placeholders; no user value is ever formatted into SQL text. | all repositories |
| Sort columns and directions come from a fixed whitelist (`SORT_COLUMNS`); anything else is rejected, not escaped. | `SqliteAnalyticsQueries.filter_lines` |
| `LIKE` wildcards typed by the user are escaped with `ESCAPE '\'`, so "50%" finds "50%". | `escape_like` |
| Predefined queries accept only their declared parameters, type- and range-checked. | `query_catalogue.py` |
| Free-form SQL runs on a `mode=ro` connection with `query_only`, an authorizer that allows only `SELECT`, reads and safe functions, a one-statement limit, a row cap and a time limit. | `DatabaseManager.run_read_only` |
| Only `database/` and `repositories/` may import `sqlite3`, and no f-string with SQL in it may interpolate anything but whitelisted names. | `tests/unit/test_layer_boundaries.py` |

The tests store `milk'); DROP TABLE items; --` as an item name and read it back
unchanged, and they try `DROP`, `ATTACH`, `PRAGMA`, stacked statements,
`load_extension` and an endless recursive query on the read-only screen.

## Concurrency

- Writes run in `DatabaseManager.transaction()`, which starts with
  `BEGIN IMMEDIATE`. A second writer waits up to `busy_timeout_ms` and then
  gets a `ConcurrencyError` ("the database is busy"), never a half-applied
  change. Nested calls use savepoints.
- File databases use WAL mode, so readers do not block the writer.
- Each editable row has a `row_version`. The repositories update with
  `WHERE ... AND row_version = ?`. If another user changed or deleted the row
  first, the update matches nothing, and the repository raises
  `ConcurrencyError` or `NotFoundError` instead of overwriting their change.
  The test `test_two_users_on_separate_connections` shows this with two
  connections to one file.

## Python data layer

| Module | Class | Role |
|---|---|---|
| `ingestion/csv_loader.py` | `CsvDataLoader` | Reads the CSV as text and checks it (implements `BasketSource`). |
| `ingestion/data_cleaner.py` | `DataCleaner` | Pure cleaning rules; returns lines, rejected rows and a `CleaningReport`. |
| `database/database_manager.py` | `DatabaseManager` | Connections, PRAGMAs, schema creation, transactions, read-only access, integrity checks. |
| `database/errors.py` | `translate()` | Turns sqlite3 errors and trigger codes into project exceptions. |
| `database/read_only.py` | `authorizer`, `Deadline` | Guards for free-form SQL. |
| `repositories/ports.py` | `BasketSource`, `ImportRepository`, `BasketRepository`, `AnalyticsQueries` | The `typing.Protocol` ports that services depend on. |
| `repositories/sqlite_import_repository.py` | `SqliteImportRepository` | Stores a cleaned dataset in one transaction. |
| `repositories/sqlite_basket_repository.py` | `SqliteBasketRepository` | CRUD for members, items, categories, aliases, baskets and lines; erasure; data for the graph. |
| `ingestion/item_categories.py` | `CATEGORIES`, `category_for()` | The hand-written item-to-category mapping. |
| `repositories/sqlite_analytics_queries.py` | `SqliteAnalyticsQueries` | Search and filters, the predefined query catalogue, read-only SQL. |
| `privacy.py` | `Pseudonymiser`, `RedactingFilter` | Keyed pseudonyms and log redaction. |
| `config.py` | `AppConfig` | Typed settings from `config/settings.toml`. |

### Cleaning rules

A row is rejected for the first rule it breaks, and the reason is stored in
`rejected_rows` with the source row number.

| Order | Rule | Rejection code |
|---|---|---|
| 1 | Member number present | `missing_member` |
| 2 | Member number is ASCII digits, greater than zero, at most 9 digits | `invalid_member` |
| 3 | Date present | `missing_date` |
| 4 | Date is a real `dd-mm-yyyy` date (`31-02-2015`, `2015-01-01` and `1-1-15` fail) | `invalid_date` |
| 5 | Date between the minimum date and today | `date_out_of_range` |
| 6 | Item present after trimming | `missing_item` |
| 7 | Item at most 100 characters, no control characters | `invalid_item` |

Rows that pass are then standardised: item names are Unicode-normalised,
whitespace runs collapse to one space, and names that differ only by case or
spacing become one item, shown with the most common spelling. Exact duplicate
member-date-item rows collapse into one line whose `quantity` is the number of
copies, and each basket gets its `basket_code`.

On the supplied file this gives: 38,765 rows read, 0 rejected, 759 duplicates
collapsed, 440 item names standardised (the trailing spaces on
`cream cheese ` and `roll products `), and 3,898 members, 167 items, 14,963
baskets and 38,006 lines.

### Import

`SqliteImportRepository.store()` first records the attempt in `import_runs`,
then loads members, items, baskets, lines and rejected rows in one
transaction with `executemany`. During the load, row-level auditing is
switched off (the switch itself is audited) so that the audit log is not
flooded with about 57,000 rows; `import_runs` is the record of the load. If any step
fails, the whole load rolls back, the run is marked `failed` with a
redacted reason, and `ImportFailedError` is raised.

Re-importing is idempotent: `ON CONFLICT DO NOTHING` for members, items and
baskets, and an upsert that sets (not adds) each line's quantity.
`mode="replace"` removes existing baskets first, so lines no longer in the file
disappear. The full file imports in about 0.7 seconds, well inside the
10-second target in NFR-06.

### Edge cases covered

| Scenario | Behaviour | Test |
|---|---|---|
| File missing, a folder, empty, header only, too large | `DataSourceError` with the file name only | `test_csv_loader.py` |
| Not UTF-8, BOM, odd header case or spacing, duplicate or missing columns, extra columns | Rejected or normalised as appropriate; extra columns dropped | `test_csv_loader.py` |
| Rows with too many fields, short rows, blank lines, quoted commas, the text "NA" | Refused with row number, padded, skipped, parsed, kept as text | `test_csv_loader.py` |
| Bad member numbers (blank, 0, negative, decimal, `1e3`, 10 digits, non-ASCII digits) | Rejected with a reason | `test_data_cleaner.py` |
| Bad dates (impossible, wrong format, two-digit year, 29 Feb in a non-leap year, future, too old) | Rejected with a reason; leap days and unpadded dates accepted | `test_data_cleaner.py` |
| Blank, whitespace-only, over-long or control-character item names | Rejected with a reason | `test_data_cleaner.py` |
| Case, spacing and Unicode variants of one item | Merged into one item | `test_data_cleaner.py` |
| Exact duplicate rows | Collapsed into `quantity` | `test_data_cleaner.py` |
| A file where every row is invalid | Import refused, database untouched | `test_import_repository.py` |
| Re-importing the same file; a smaller file; replace mode | No duplicates; quantities set; stale lines removed only in replace mode | `test_import_repository.py` |
| Import failing half-way | Full rollback, failed run recorded, auditing restored | `test_import_repository.py` |
| Unknown member, basket, line or item | `NotFoundError`, or an empty list for searches | `test_basket_repository.py` |
| Duplicate basket, duplicate line, rename onto an existing item | `DuplicateRecordError` with a clear message | `test_basket_repository.py` |
| Deleting an item still in use, orphan lines, broken basket codes | Blocked by foreign keys and triggers | `test_schema.py` |
| Two users editing the same line or basket | Second edit gets `ConcurrencyError`; a deleted row gives `NotFoundError` | `test_basket_repository.py` |
| Two writers at the same moment | Second waits, then `ConcurrencyError` | `test_database_manager.py` |
| SQL injection in item names, codes, parameters, sort columns and free-form SQL | Stored or rejected safely | several |
| A synonym typed by a user or present in a later file | Resolves to the existing item; quantities are merged | `test_basket_repository.py`, `test_import_repository.py` |
| A new item with no known category | Goes to "Uncategorised" and can be moved later (with version check) | `test_basket_repository.py` |
| Calendar attributes that disagree with the date; editing the calendar | Rejected by `CHECK` and trigger | `test_schema_relationships.py` |
| Deleting an import run, or rewriting where a row came from | Blocked | `test_schema_relationships.py` |
| Manual baskets surviving a re-import | Keep `entry_source = 'manual'` | `test_import_repository.py` |
| Empty database | Every view and predefined query runs and returns no rows or zeros | `test_analytics_queries.py`, `test_schema.py` |
| A different pseudonym key | Refused before any member is written | `test_basket_repository.py` |

There are 307 tests. Run them with `pytest`; the real-dataset check
(`pytest -m dataset`) runs only when the CSV is in `data/raw/`.

## Example queries and results

These come from the predefined catalogue in
`repositories/query_catalogue.py`, run on the full dataset.

```sql
-- top_items (limit 5)
SELECT item_name, category_name, basket_count, total_quantity, member_count,
       basket_share_pct
FROM v_item_popularity
WHERE basket_count > 0
ORDER BY basket_count DESC, item_name
LIMIT :limit;
```

| item_name | category_name | basket_count | total_quantity | member_count | basket_share_pct |
|---|---|---|---|---|---|
| whole milk | Dairy and eggs | 2363 | 2502 | 1786 | 15.792 |
| other vegetables | Fruit and vegetables | 1827 | 1898 | 1468 | 12.21 |
| rolls/buns | Bakery | 1646 | 1716 | 1363 | 11.0 |
| soda | Soft and hot drinks | 1453 | 1514 | 1222 | 9.711 |
| yogurt | Dairy and eggs | 1285 | 1334 | 1103 | 8.588 |

```sql
-- category_popularity (first 5 of 18)
SELECT category_name, category_group, item_count, basket_count, total_quantity,
       basket_share_pct
FROM v_category_popularity
ORDER BY basket_count DESC, category_name;
```

| category_name | category_group | item_count | basket_count | total_quantity | basket_share_pct |
|---|---|---|---|---|---|
| Dairy and eggs | Chilled and frozen | 13 | 6340 | 7684 | 42.371 |
| Fruit and vegetables | Fresh food | 11 | 5724 | 6707 | 38.254 |
| Bakery | Fresh food | 9 | 3828 | 4267 | 25.583 |
| Meat and poultry | Fresh food | 12 | 3710 | 4032 | 24.794 |
| Soft and hot drinks | Drinks | 9 | 3624 | 4034 | 24.22 |

```sql
-- weekday_activity
SELECT day_name, is_weekend, days_with_baskets, basket_count, baskets_per_day, line_count
FROM v_weekday_activity
ORDER BY day_of_week;
```

Every weekday has 104 trading days and between 19.9 and 21.0 baskets per
day, with no weekend peak. Real supermarket data usually shows a clear weekly
pattern, so this flatness suggests the dataset may be synthetic or resampled.
That limits what weekday analysis can claim and is worth noting in the report.

```sql
-- top_item_pairs (limit 5)
SELECT item_a, item_b, pair_count, support, confidence_a_to_b, confidence_b_to_a, lift
FROM v_item_pairs
WHERE pair_count >= :min_count
ORDER BY pair_count DESC, lift DESC, item_a, item_b
LIMIT :limit;
```

| item_a | item_b | pair_count | support | conf. a→b | conf. b→a | lift |
|---|---|---|---|---|---|---|
| whole milk | other vegetables | 222 | 0.0148 | 0.094 | 0.122 | 0.77 |
| whole milk | rolls/buns | 209 | 0.0140 | 0.088 | 0.127 | 0.80 |
| whole milk | soda | 174 | 0.0116 | 0.074 | 0.120 | 0.76 |
| whole milk | yogurt | 167 | 0.0112 | 0.071 | 0.130 | 0.82 |
| rolls/buns | other vegetables | 158 | 0.0106 | 0.096 | 0.086 | 0.79 |

The most frequent pairs all have a lift below 1: they occur together *less*
often than chance would predict. Baskets here are small (mean 2.54 items,
median 2), so popular items are counted together mainly because they are
popular. Ranking recommendations by raw co-occurrence alone would therefore
mostly recommend whole milk; this is worth discussing in the report and is a
reason to show lift beside count.

```sql
-- basket_size_stats
-- baskets 14963 | mean 2.54 | median 2 | min 1 | max 10
```

## Decisions and alternatives

| Decision | Alternative | Why |
|---|---|---|
| Collapse duplicates into `quantity` | Drop duplicates, or keep them as separate rows | Keeps all information without breaking the `(basket, item)` key; analytics can count presence or units. |
| `basket_code` stored and checked by triggers | Compute it in every query | It is the identifier users see (FR-08); storing it lets it be unique and indexed. |
| Keyed pseudonym (HMAC) | Plain hash of the member number | A plain hash of a 4-digit number can be reversed by trying all 10,000 values. |
| Optimistic locking with `row_version` | Last write wins | Last write wins silently loses another user's edit. |
| Audit switched off during bulk load | Audit every imported row | About 57,000 audit rows per import add nothing that `import_runs` and the file hash do not already prove. |
| Separate `ImportRepository` port | Put bulk load on `BasketRepository` | Bulk load has different transaction and audit behaviour from single-record CRUD; one port per responsibility. |
| Query catalogue in Python (`query_catalogue.py`) | `queries.sql` file as planned in 02 | Each query needs its parameter types and limits next to its SQL; a Python mapping keeps them together and testable. |
