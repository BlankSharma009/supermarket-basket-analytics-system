# Supermarket Basket Data Management and AI-Ready Analytics System

A Python 3.11+ application that loads, cleans, stores, queries, analyses and
visualises supermarket basket data, built for the WM9QF-15 Programming for
Artificial Intelligence individual assessment. It uses SQLite, pandas,
matplotlib, Streamlit and pytest.

> **Status:** design stage. The code, schema and dashboard are not built yet.
> See [docs/01_requirements.md](docs/01_requirements.md) for what the system
> will do and [docs/02_architecture.md](docs/02_architecture.md) for how it is
> structured.

## Key features

### 1. Data ingestion and preparation

- Loads `Supermarket_dataset_PAI.csv` and validates the required columns.
- Parses `dd-mm-yyyy` dates into ISO format and rejects invalid records.
- Standardises item names by trimming whitespace and matching case-insensitively.
- Collapses exact duplicate rows into a single basket line with a `quantity`.
- Builds a basket identifier from the member number and purchase date.

### 2. Relational data storage

- Persists cleaned data in SQLite across four normalised tables: `members`,
  `items`, `transactions` and `basket_items`.
- Enforces integrity with primary keys, foreign keys and constraints.
- Indexes member, date and item columns for fast lookups.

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

## Planned layout

```text
config/           configuration (paths, defaults, thresholds)
data/raw/         input CSV
data/processed/   cleaned CSV and SQLite database
docs/             requirements and design documents
src/              application packages (loading, cleaning, database,
                  repositories, analytics, algorithms, visualisation,
                  export, logging, Streamlit UI)
tests/            pytest suite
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

## Run the app

Once the dashboard is built, run it from the repository root:

```text
streamlit run src/app.py
```

## Run the tests

```text
pytest
```

## Documents

- [docs/01_requirements.md](docs/01_requirements.md): functional and
  non-functional requirements, traceability to the brief, open questions and
  assumptions.
- [docs/02_architecture.md](docs/02_architecture.md): solution architecture
  (layered design with ports and adapters at the data boundary), component
  responsibilities, class and sequence diagrams, and design decisions.

## Use of AI

This assessment permits AI collaboration. Any AI-assisted code or text is
reviewed, tested and modified before use, and its use is disclosed in the
reflective report.
