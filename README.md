# Supermarket Basket Data Management and AI-Ready Analytics System

A Python 3.11+ application that loads, cleans, stores, queries, analyses and
visualises supermarket basket data, built for the WM9QF-15 Programming for
Artificial Intelligence individual assessment. It uses SQLite, pandas,
matplotlib, Streamlit and pytest.

> **Status:** all layers are built and tested: data layer, services and
> algorithms, and the Streamlit dashboard. See
> [docs/03_database_design.md](docs/03_database_design.md),
> [docs/04_services_and_algorithms.md](docs/04_services_and_algorithms.md) and
> [docs/05_dashboard.md](docs/05_dashboard.md).

![Dashboard overview](docs/images/dashboard/01_overview.png)

## Key features

### 1. Data ingestion and preparation

- Loads `Supermarket_dataset_PAI.csv` and validates the required columns.
- Parses `dd-mm-yyyy` dates into ISO format and rejects invalid records.
- Standardises item names by trimming whitespace and matching case-insensitively.
- Collapses exact duplicate rows into a single basket line with a `quantity`.
- Builds a basket identifier from the member number and purchase date.

### 2. Relational data storage

- Persists cleaned data in SQLite in 12 normalised tables: the core
  `members`, `items`, `transactions` and `basket_items`, plus categories,
  item aliases, a calendar dimension, import history and an audit log (see
  the [ER diagram](docs/images/er_diagram.png)).
- Enforces integrity with primary keys, foreign keys, `CHECK` constraints and
  51 triggers (consistency, optimistic locking, timestamps and an append-only
  audit log).
- Indexes member, date and item columns for fast lookups.
- Protects privacy with keyed member pseudonyms, aggregate-only views with
  small-cell suppression, identifier-free logs and audit records, and a
  right-to-erasure operation.
- Uses parameterised SQL only, whitelisted sort columns, and a read-only,
  time-limited connection for free-form SQL.

### 3. Record management and search

- Full CRUD support for baskets and basket items.
- Filtering by member, item, date, date range, month, year, basket size and
  item frequency, with multiple criteria combinable in a single query.

### 4. Basket analytics

| Area | Insight |
|---|---|
| Overview | Total records, unique members, unique items and baskets |
| Item popularity | Most and least frequently purchased items |
| Member activity | Most active members and purchases per member |
| Trends | Daily and monthly basket activity |
| Basket composition | Basket size distribution |
| Item associations | Frequent item pairs with support, confidence and lift |
| Recommendations | "Customers who bought this also bought…" |

### 5. Data structures and algorithms

- **Item co-occurrence graph:** a weighted adjacency list in which items are
  nodes and edge weights count shared baskets.
- **Top-k recommendation:** heap-based ranking of related items in
  O(n log k) time.
- **Graph traversal:** breadth-first search to explore item neighbourhoods.

### 6. Dashboard, reporting and logging

- Interactive Streamlit dashboard with charts and SQL query results.
- Export of filtered data and reports to CSV and Excel.
- Timestamped activity and error logging to file.

## Architecture

![Solution architecture](docs/images/solution_architecture.png)

See [docs/02_architecture.md](docs/02_architecture.md) for the full design.

## Dataset

`Supermarket_dataset_PAI.csv` has three columns, `Member_number`, `Date` and
`itemDescription`: 38,765 rows, 3,898 members, 167 items and 14,963
member-date baskets from 2014 to 2015. It has no prices, so the analysis covers
basket behaviour rather than sales revenue. Place the file in `data/raw/`
(the path is set in the configuration file).

## Layout

```text
config/settings.toml          paths, limits and privacy settings
data/raw/                     input CSV (not committed)
data/processed/               SQLite database and pseudonym key (not committed)
docs/                         requirements and design documents
src/basket_analytics/
    config.py                 AppConfig
    exceptions.py             typed errors shared by all layers
    logging_setup.py          rotating, redacting activity log
    privacy.py                member pseudonyms and log redaction
    models/                   dataclasses: Member, Item, Basket, BasketLine,
                              CleaningReport, LineFilter, QueryResult
    ingestion/                CsvDataLoader, DataCleaner
    database/                 schema.sql, DatabaseManager, read-only SQL guard
    repositories/             ports (Protocols) and their SQLite adapters
    algorithms/               CoOccurrenceGraph, top_k (bounded heap), BFS
    services/                 import, basket CRUD, query, analytics, algorithms,
                              charts and exports
    bootstrap.py              composition root: wires adapters into services
    import_data.py            command-line import
    frontend/                 Streamlit dashboard: app.py, state, components, pages/
app.py                        dashboard entry point (streamlit run app.py)
.streamlit/config.toml        dashboard theme
outputs/                      charts (PNG) and exports (CSV, Excel), not committed
tests/
    unit/                     cleaner, loader, privacy, config, models,
                              algorithms, layering
    integration/              schema, database manager, repositories, queries,
                              services, CLI, and end-to-end checks on the real
                              dataset
    frontend/                 every dashboard page run headless with AppTest
```

## Set up (macOS / Linux)

```text
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

## Set up (Windows, PowerShell)

```text
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

## Import the data from the command line

With the CSV in `data/raw/`:

```text
python -m basket_analytics.import_data                    # import (merge)
python -m basket_analytics.import_data --replace          # rebuild from scratch
python -m basket_analytics.import_data --export-cleaned --charts --report
```

`--export-cleaned` writes the cleaned data with pseudonymised members,
`--charts` saves seven PNG charts to `outputs/charts/`, and `--report` writes
an Excel workbook to `outputs/exports/`.

## Run the app

From the repository root:

```text
streamlit run app.py
```

It opens at http://localhost:8501. If the database is empty, open
**Data import** and press **Run import**. To use another settings file, set
`BASKET_CONFIG=path/to/settings.toml`.

## Run the tests

```text
pytest                 # 442 tests, about 30 seconds
pytest -m dataset      # only the end-to-end check on the real CSV in data/raw/
pytest --cov           # with coverage
ruff check src tests   # lint
```

## Documents

- [docs/01_requirements.md](docs/01_requirements.md): functional and
  non-functional requirements, traceability to the brief, open questions and
  assumptions.
- [docs/02_architecture.md](docs/02_architecture.md): solution architecture
  (layered design with ports and adapters at the data boundary), component
  responsibilities, class and sequence diagrams, and design decisions.
- [docs/03_database_design.md](docs/03_database_design.md): schema, ER
  diagram, constraints, triggers, views, privacy, SQL injection protection,
  concurrency, cleaning rules, edge cases and example queries.
- [docs/04_services_and_algorithms.md](docs/04_services_and_algorithms.md):
  services, algorithm complexity, heap versus SQL results, recommendation
  findings, chart and export safety, and tests.
- [docs/05_dashboard.md](docs/05_dashboard.md): dashboard pages, screenshots,
  privacy and usability choices, concurrency and tests.

## Use of AI

This assessment permits AI collaboration. Any AI-assisted code or text is
reviewed, tested and modified before use, and its use is disclosed in the
reflective report.
