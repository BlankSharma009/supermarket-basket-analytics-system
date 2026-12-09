# Requirements Specification

This specification describes the intended Python 3.11+ Supermarket Basket Data
Management and AI-Ready Analytics System for the WM9QF-15 Programming for
Artificial Intelligence individual assessment. It is based on the assessment
brief, the scenario, and a profile of the supplied dataset
(`Supermarket_dataset_PAI.csv`). It is a statement of intent, not an
implementation-status audit.

## Dataset profile

The requirements below are grounded in these observed properties of the supplied CSV.

| Property | Observed value |
|---|---|
| Columns | `Member_number`, `Date` (`dd-mm-yyyy`), `itemDescription` |
| Raw rows | 38,765 (CRLF line endings, no blank cells) |
| Members | 3,898 (IDs 1000–5000) |
| Distinct items | 167 raw labels |
| Date range | 01-01-2014 to 30-12-2015 (728 distinct dates, all valid) |
| Baskets (member + date) | 14,963 |
| Exact duplicate rows | 759, affecting 707 baskets (up to 4 copies of one row) |
| Item-name noise | trailing spaces (`cream cheese `, `roll products `) and two mixed-case labels (`UHT-milk`, `Instant food products`); after trimming and case-folding, no two labels collide, so 167 items remain |
| Not present | price, revenue, profit, branch, city, gender, payment method, customer type, rating |

## Functional requirements

| Group | ID | Requirement | Priority |
|---|---|---|---|
| **Data loading** | FR-01 | Load the basket dataset from a CSV file whose path is set in the configuration file, and let the user reload or refresh it from the user interface. | Must |
| | FR-02 | Validate that the columns `Member_number`, `Date`, and `itemDescription` are present, and stop the import with a clear message naming any missing column. | Must |
| **Cleaning and validation** | FR-03 | Detect and report missing values in every column; drop rows with a missing member, date, or item and record how many were dropped. | Must |
| | FR-04 | Parse `Date` from `dd-mm-yyyy` into an ISO `YYYY-MM-DD` date; reject and report rows with an invalid or out-of-range date instead of storing them. | Must |
| | FR-05 | Validate that `Member_number` is a positive integer; reject and report rows that are not. | Must |
| | FR-06 | Standardise item names by trimming surrounding whitespace, collapsing repeated spaces, and comparing case-insensitively, so that variants such as `cream cheese ` and `cream cheese` map to one item (in the supplied file this only trims names, but the rule protects later imports and manual entries); keep a consistent display name for each item. | Must |
| | FR-07 | Detect exact duplicate member-date-item rows and handle them by the documented rule: collapse each group into one basket line with a `quantity` equal to the number of copies, so no information is lost and analyses can count either item presence or quantity. | Must |
| | FR-08 | Create a basket identifier from `Member_number` and the cleaned date (for example `1808_2015-07-21`), and group all items bought by the same member on the same date into one basket. | Must |
| | FR-09 | Produce a cleaning report listing rows read, rows rejected by reason, duplicates collapsed, item names standardised, and final counts of members, items, baskets, and basket lines. | Must |
| | FR-10 | Export the cleaned dataset to CSV. | Should |
| **Database** | FR-11 | Store the cleaned data in SQLite using four tables: `members`, `items`, `transactions` (one row per basket), and `basket_items` (one row per item in a basket, with `quantity`), with primary keys, foreign keys, and `NOT NULL` / `UNIQUE` / `CHECK` constraints. | Must |
| | FR-12 | Create the schema from a versioned SQL file, enable foreign-key enforcement, and add indexes on member, date, and item lookups. | Must |
| | FR-13 | Insert cleaned records in a single transaction so that a failed import leaves the database unchanged; make re-import idempotent (reloading the same file does not create duplicates). | Must |
| **CRUD** | FR-14 | Create: let the user add a new basket for a member and date, and add items to an existing basket, creating the member or item if it does not yet exist. | Must |
| | FR-15 | Read: let the user retrieve a basket and its items by basket ID, and list baskets for a member. | Must |
| | FR-16 | Update: let the user change an item's quantity in a basket, replace an item in a basket, and correct a basket's date or member, rejecting changes that would create a duplicate basket or line. | Must |
| | FR-17 | Delete: let the user remove an item from a basket and delete a whole basket (its lines are removed by cascade), after a confirmation step. | Must |
| **Search and filter** | FR-18 | Let the user search and filter basket records by member number, item description (partial, case-insensitive match), single date, date range, month, year, basket size range, and item frequency band, and combine at least three of these criteria in one query. | Must |
| | FR-19 | Let the user run predefined, parameterised SQL queries and view both the SQL text and the result table. | Must |
| **Analytics** | FR-20 | Show summary counts: total records (raw and cleaned), unique members, unique items, and baskets. | Must |
| | FR-21 | Show the top-N most and least frequently purchased items, counted by the number of baskets containing each item. | Must |
| | FR-22 | Show the most active members and the number of baskets and items per member. | Must |
| | FR-23 | Show daily and monthly basket activity over the dataset period. | Must |
| | FR-24 | Show basket size analysis: distribution of distinct items per basket, with mean, median, minimum, and maximum. | Must |
| | FR-25 | Show the most common item pairs bought in the same basket, with support (share of baskets containing the pair), confidence, and lift. | Must |
| | FR-26 | Given an item, show “customers who bought this also bought…” recommendations ranked by co-occurrence strength, with the evidence (co-occurrence count and confidence) for each. | Must |
| | FR-27 | Show repeat-purchase behaviour: how many members bought an item on more than one date, and the items with the highest repeat-purchase rate. | Should |
| | FR-28 | Apply the active filters (FR-18) to the analytics so that every summary and chart can be produced for a filtered subset. | Should |
| **Data structures and algorithms** | FR-29 | Build an item co-occurrence graph as a weighted adjacency list, where items are nodes and an edge between two items carries the number of baskets in which both appear. | Must |
| | FR-30 | Run a related-item recommendation algorithm on the graph that returns the top-k neighbours of an item by edge weight, using a bounded heap (`heapq`). | Must |
| | FR-31 | Identify highly connected items by degree and weighted degree, and use breadth-first traversal to list items within a chosen number of hops of a given item. | Should |
| | FR-32 | Rank top-k items, members, and largest baskets with a heap and compare the result with the equivalent SQL `ORDER BY … LIMIT` query to check correctness. | Should |
| **Visualisation** | FR-33 | Produce at least these charts: bar chart of most frequently purchased items, line chart of baskets over time (daily or monthly), bar chart of most active members, histogram of basket sizes, and a co-occurrence network chart for the top items. | Must |
| | FR-34 | Provide a Streamlit dashboard from which the user can load or refresh the data, view cleaned records, run SQL queries, filter data, perform CRUD operations, view statistics, run the algorithm, view charts, and export outputs. | Must |
| **Export and reports** | FR-35 | Export filtered records and analytics tables to CSV, and a combined analytics report to Excel (one sheet per table). | Must |
| | FR-36 | Save charts as PNG files for use in the report. | Should |
| **Logging** | FR-37 | Log user activity (imports, queries, CRUD changes, exports, algorithm runs) and errors to a rotating log file with timestamps. | Must |

## Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-01 | **Usability:** Every screen shall label its inputs, show sensible defaults (for example top 10, the full date range), and explain validation errors in terms of what the user must fix. |
| NFR-02 | **Reliability:** Invalid input, a missing or malformed CSV, or a failed database write shall never crash the application or leave partial data; database writes run in transactions and are rolled back on error. |
| NFR-03 | **Data integrity:** Foreign keys and constraints shall prevent orphaned basket lines, duplicate baskets for the same member and date, and duplicate items within a basket. |
| NFR-04 | **Maintainability:** Code shall be organised into classes with single responsibilities across loading, cleaning, database access, repositories, analytics, algorithms, visualisation, exporting, logging, and the user interface, with type hints and docstrings, and with the UI calling services rather than SQL directly. |
| NFR-05 | **Security:** All SQL shall use parameterised queries with Python's standard `sqlite3` module (no string-built SQL from user input); the free-form query screen shall be read-only. |
| NFR-06 | **Performance:** Importing and cleaning the full dataset shall complete in under 10 seconds, and filters, summaries, and the top-k recommendation shall return in under 2 seconds on a typical laptop. |
| NFR-07 | **Efficiency:** The graph and heap algorithms shall have documented time and space complexity in Big-O notation, and top-k selection shall run in O(n log k) rather than sorting every candidate. |
| NFR-08 | **Scalability:** The design shall allow the database backend and data loader to be replaced (for example by PostgreSQL or chunked loading) without changing analytics or UI code. |
| NFR-09 | **Testability:** Core behaviour (validation, cleaning rules, CRUD, filters, graph construction, top-k results) shall be covered by automated pytest tests that run against a temporary database. |
| NFR-10 | **Configurability:** File paths, database location, log settings, and default parameters (top-N, minimum support) shall be read from a configuration file rather than hard-coded. |
| NFR-11 | **Readability:** Code shall follow PEP 8, be checked by a linter and formatter, and use clear names that match the basket domain. |
| NFR-12 | **Portability:** The application shall run on Windows, macOS, and Linux with Python 3.11+ and the dependencies listed in `pyproject.toml`. |
| NFR-13 | **Privacy:** Member numbers are pseudonymous; the system shall not attempt to link them to real people, and exports shall contain only the dataset's own fields and derived values. |

## Traceability

Scenario section 1 = software design and OOP; 2 = loading, cleaning and
preparation; 3 = SQL database and CRUD; 4 = basket analytics and AI-ready
insights; 5 = data structures and algorithms; 6 = presentation, visualisation
and output; 7 = extension features.

| ID | Scenario section met |
|---|---|
| FR-01 | 2, 6 |
| FR-02 | 2 |
| FR-03 | 2 |
| FR-04 | 2 |
| FR-05 | 2 |
| FR-06 | 2 |
| FR-07 | 2 |
| FR-08 | 2 |
| FR-09 | 2 |
| FR-10 | 2, 7 |
| FR-11 | 3 |
| FR-12 | 3 |
| FR-13 | 3 |
| FR-14 | 3, 7 |
| FR-15 | 3 |
| FR-16 | 3, 7 |
| FR-17 | 3, 7 |
| FR-18 | 3, 4 |
| FR-19 | 3, 6 |
| FR-20 | 4 |
| FR-21 | 4 |
| FR-22 | 4 |
| FR-23 | 4 |
| FR-24 | 4 |
| FR-25 | 4 |
| FR-26 | 4, 5 |
| FR-27 | 4 |
| FR-28 | 4 |
| FR-29 | 5 |
| FR-30 | 5 |
| FR-31 | 5 |
| FR-32 | 5 |
| FR-33 | 6 |
| FR-34 | 6 |
| FR-35 | 6, 7 |
| FR-36 | 6 |
| FR-37 | 1, 7 |
| NFR-01 | 6 |
| NFR-02 | 1, 3, 7 |
| NFR-03 | 3 |
| NFR-04 | 1 |
| NFR-05 | 3 |
| NFR-06 | 4 |
| NFR-07 | 5 |
| NFR-08 | 1, 3 |
| NFR-09 | 1, 7 |
| NFR-10 | 1, 7 |
| NFR-11 | 1 |
| NFR-12 | 1 |
| NFR-13 | 4 |

## Open questions

| Question | Default assumption for the prototype |
|---|---|
| Do repeated member-date-item rows mean duplicate entries or several units bought? | The dataset cannot tell us. Keep one basket line per item with `quantity` = number of copies. Item-frequency and co-occurrence analytics count presence in a basket (each item once per basket); quantity-weighted counts are available as an alternative view. The report discusses both readings. |
| Is a basket really one member's purchases on one calendar day? | Yes, as the brief specifies. Several visits by one member on the same day merge into one basket; this limitation is stated in the report. |
| Should case variants such as `UHT-milk` and `uht-milk` be treated as one item? | Yes. Matching is case-insensitive after trimming, and the first stored spelling is kept as the display name. The supplied file has no such collisions, but new records added through CRUD could create them. |
| Which data structure and algorithm option should be used? | Option A, an item co-occurrence graph with heap-based top-k recommendation and BFS traversal; a heap (Option B) also ranks top items, members, and baskets. |
| Which presentation layer should be used? | A Streamlit dashboard, with matplotlib for saved chart images. |
| Should the free-form SQL screen allow writes? | No. It is read-only; all changes go through the CRUD screens so that validation and logging always apply. |
| What thresholds apply to item-combination analysis? | Pairs must appear in at least 10 baskets by default (configurable) to avoid ranking chance pairs. |

## Assumptions

- The supplied CSV is the single authoritative data source; no external or synthetic data is added to it.
- The dataset has no prices, so analytics cover basket behaviour, member activity, dates, item frequency, basket size, and item relationships, not sales performance.
- Member numbers are already pseudonymous identifiers and are not personal data that needs further masking for this prototype.
- The application is single-user and runs locally; there is no login or multi-user concurrency.
- Default thresholds (top-N = 10, minimum pair count = 10) are provisional and are set in the configuration file.
