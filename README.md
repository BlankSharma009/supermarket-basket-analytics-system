# Supermarket Basket Data Management and AI-Ready Analytics System

A Python 3.11+ application that loads, cleans, stores, queries, analyses and
visualises supermarket basket data, built for the WM9QF-15 Programming for
Artificial Intelligence individual assessment. It uses SQLite, pandas,
matplotlib, Streamlit and pytest.

> **Status:** requirements stage. The code, schema and dashboard are not built
> yet. See [docs/01_requirements.md](docs/01_requirements.md) for what the
> system will do.

## What it does

- **Load and clean** `Supermarket_dataset_PAI.csv`: validate columns, parse
  `dd-mm-yyyy` dates, standardise item names, collapse exact duplicate rows into
  a `quantity`, and build a basket ID from member number and date.
- **Store** the cleaned data in SQLite (`members`, `items`, `transactions`,
  `basket_items`) with keys, constraints and indexes.
- **CRUD and search**: add, view, update and delete baskets and basket items;
  filter by member, item, date, date range, month, year, basket size and item
  frequency.
- **Analytics**: summary counts, most and least popular items, most active
  members, daily and monthly activity, basket sizes, common item pairs
  (support, confidence, lift) and "customers who bought this also bought…".
- **Data structures and algorithms**: an item co-occurrence graph (weighted
  adjacency list) with heap-based top-k recommendation and BFS traversal.
- **Dashboard**: a Streamlit app with charts, SQL query results and CSV/Excel
  exports. User activity is logged to a file.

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

## Use of AI

This assessment permits AI collaboration. Any AI-assisted code or text is
reviewed, tested and modified before use, and its use is disclosed in the
reflective report.
