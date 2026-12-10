# Solution Architecture

This document describes the architecture of the Supermarket Basket Data
Management and AI-Ready Analytics System. It shows how the requirements in
[01_requirements.md](01_requirements.md) map onto components, classes and data
flows, and why this design was chosen over the alternatives. It is a design
statement for the prototype. The code follows it, and any later departure from
it is recorded in the decision log at the end.

## Architectural style

The system is a **layered application with ports and adapters at the data
boundary**. It runs as one local Python process. There are five layers, and
each layer depends only on the layer below it:

1. **Presentation:** a Streamlit dashboard, split into one page per task.
2. **Application services:** use-case classes that validate input, coordinate
   work and log activity. The UI calls only these classes.
3. **Domain:** plain data classes (members, items, baskets, lines, cleaning
   report) and the in-memory algorithms (co-occurrence graph, heap-based top-k
   and breadth-first search). This layer has no I/O.
4. **Ports:** `typing.Protocol` interfaces that say what the services need from
   storage and data sources, without saying how it is done.
5. **Adapters and infrastructure:** SQLite repositories, the database manager,
   the CSV loader, and file exporters, which implement the ports.

There are two cross-cutting concerns, **configuration** and
**activity/error logging**. They are injected into the classes that need them
rather than imported as globals. A single **composition root**
(`bootstrap.py`) builds every object once and hands the services to the UI.

A separate **import pipeline** (load → clean → validate → store) is one of the
application services. It can be run from the dashboard or from the command
line, so the database can be rebuilt reproducibly without opening the UI.

## Solution architecture diagram

![Solution architecture](images/solution_architecture.png)

The image is rendered from [images/solution_architecture.html](images/solution_architecture.html).
The Mermaid version below shows the same structure with its dependency arrows,
and GitHub renders it directly.

```mermaid
flowchart TB
    user([Supermarket analyst])

    subgraph P["Presentation layer (Streamlit)"]
        direction LR
        ui_data[Data load and cleaning]
        ui_records[Records and CRUD]
        ui_search[Search and filter]
        ui_sql[SQL queries]
        ui_analytics[Analytics and charts]
        ui_reco[Recommendations]
        ui_export[Export]
    end

    subgraph S["Application services"]
        direction LR
        import_svc[ImportService]
        basket_svc[BasketService]
        query_svc[QueryService]
        analytics_svc[BasketAnalytics]
        algo_svc[AlgorithmService]
        vis_svc[VisualisationService]
        export_svc[ReportExporter]
    end

    subgraph D["Domain (no I/O)"]
        direction LR
        models[Models: Member, Item,<br/>Basket, BasketLine,<br/>CleaningReport]
        cleaner[DataCleaner<br/>cleaning rules]
        cograph[CoOccurrenceGraph<br/>weighted adjacency list]
        heap[TopK ranker<br/>heapq, O n log k]
        bfs[BFS neighbourhood]
    end

    subgraph PO["Ports (typing.Protocol)"]
        direction LR
        p_source[[BasketSource]]
        p_repo[[BasketRepository]]
        p_query[[AnalyticsQueries]]
    end

    subgraph A["Adapters and infrastructure"]
        direction LR
        loader[CsvDataLoader]
        sqlite_repo[SqliteBasketRepository]
        sqlite_q[SqliteAnalyticsQueries]
        dbm[DatabaseManager<br/>connections, schema,<br/>transactions]
    end

    subgraph X["Cross-cutting"]
        direction TB
        cfg[AppConfig<br/>settings.toml]
        log[ActivityLogger<br/>rotating log file]
        root[bootstrap.py<br/>composition root]
    end

    csv[(Supermarket_dataset_PAI.csv)]
    db[(basket.db<br/>SQLite)]
    out[(CSV, Excel and<br/>PNG exports)]
    logs[(logs/app.log)]

    user --> P
    P --> S
    S --> D
    S --> PO
    loader -. implements .-> p_source
    sqlite_repo -. implements .-> p_repo
    sqlite_q -. implements .-> p_query
    loader --> csv
    sqlite_repo --> dbm
    sqlite_q --> dbm
    dbm --> db
    export_svc --> out
    vis_svc --> out
    log --> logs
    root -. wires .-> S
    root -. wires .-> A
    cfg -.-> root
```

## Components and responsibilities

The class names follow the list suggested in the brief. `UserInterface` is
the Streamlit app, and `BasketRepository` is split into a port and its
SQLite adapter.

| Layer | Component | Responsibility | Main requirements |
|---|---|---|---|
| Presentation | `frontend/app.py` and `frontend/pages/*` (`UserInterface`) | Render forms, tables and charts; turn user actions into service calls; show validation errors in plain language. Contains no SQL and no business rules. | FR-34, NFR-01 |
| Services | `ImportService` | Run the import pipeline: load the CSV, clean it, write it to the database in one transaction, and return the `CleaningReport`. | FR-01–FR-10, FR-13 |
| Services | `BasketService` | Create, read, update and delete baskets and lines, with validation and duplicate checks before each write. | FR-14–FR-17, NFR-03 |
| Services | `QueryService` | Combined filters and the catalogue of predefined, parameterised SQL queries; returns both the SQL text and the result. | FR-18, FR-19, NFR-05 |
| Services | `BasketAnalytics` | Summary counts, item and member rankings, trends, basket sizes, pair support/confidence/lift and repeat purchases, for the full data or a filtered subset. | FR-20–FR-28 |
| Services | `AlgorithmService` | Build and cache the co-occurrence graph, run top-k recommendation and BFS, and compare heap results with SQL `ORDER BY … LIMIT`. | FR-29–FR-32, NFR-07 |
| Services | `VisualisationService` | Build matplotlib figures for the dashboard and save them as PNG. | FR-33, FR-36 |
| Services | `ReportExporter` | Write filtered records and analytics tables to CSV, and a multi-sheet Excel report. | FR-10, FR-35 |
| Domain | `models` | Immutable dataclasses with type hints: `Member`, `Item`, `Basket`, `BasketLine`, `CleaningReport`. | NFR-04 |
| Domain | `DataCleaner` | Pure cleaning rules on a pandas DataFrame: missing values, date parsing, member validation, item name standardisation, duplicate collapse, basket IDs. | FR-03–FR-09 |
| Domain | `CoOccurrenceGraph`, `TopKRanker`, `bfs_neighbourhood` | The advanced data structure and its algorithms, with documented Big-O costs. | FR-29–FR-32 |
| Ports | `BasketSource`, `BasketRepository`, `AnalyticsQueries` | Interfaces the services depend on. A test fake or another database can implement them. | NFR-08, NFR-09 |
| Adapters | `CsvDataLoader` | Read the CSV with the configured path and check the required columns. | FR-01, FR-02 |
| Adapters | `SqliteBasketRepository`, `SqliteAnalyticsQueries` | Parameterised SQL for CRUD and analytics using `sqlite3`. | FR-11–FR-19, NFR-05 |
| Adapters | `DatabaseManager` | Open connections with `PRAGMA foreign_keys = ON`, create the schema from `schema.sql`, provide a transaction context manager, and open read-only connections for the SQL screen. | FR-11–FR-13, NFR-02 |
| Cross-cutting | `AppConfig` | Load `config/settings.toml` into a typed, frozen dataclass. | NFR-10 |
| Cross-cutting | `ActivityLogger` | Wrap the standard `logging` module with a rotating file handler; record imports, queries, CRUD changes, exports, algorithm runs and errors. | FR-37 |
| Cross-cutting | `bootstrap.py` | Composition root: build config, logger, database manager, adapters and services once (cached with `st.cache_resource`). | NFR-04, NFR-08 |

## Class diagram

```mermaid
classDiagram
    direction LR

    class BasketSource {
        <<Protocol>>
        +load() DataFrame
    }
    class BasketRepository {
        <<Protocol>>
        +add_basket(member_id, date) str
        +add_line(basket_id, item, quantity)
        +get_basket(basket_id) Basket
        +list_baskets(member_id) list~Basket~
        +update_line(basket_id, item, quantity)
        +delete_basket(basket_id)
        +basket_item_sets() Iterable~set~
    }
    class AnalyticsQueries {
        <<Protocol>>
        +run(query_name, params) DataFrame
        +filter_lines(criteria) DataFrame
    }

    class CsvDataLoader
    class SqliteBasketRepository
    class SqliteAnalyticsQueries
    class DatabaseManager {
        +connect() Connection
        +transaction() ContextManager
        +create_schema()
        +read_only() Connection
    }

    class DataCleaner {
        +clean(raw) tuple~DataFrame, CleaningReport~
    }
    class ImportService {
        +run_import() CleaningReport
    }
    class BasketService
    class QueryService
    class BasketAnalytics
    class AlgorithmService {
        +recommend(item, k) list
        +neighbourhood(item, hops) list
    }
    class CoOccurrenceGraph {
        -adjacency dict~str, dict~str, int~~
        +add_basket(items)
        +neighbours(item) dict
        +degree(item) int
    }
    class TopKRanker {
        +top_k(scores, k) list
    }
    class VisualisationService
    class ReportExporter
    class ActivityLogger
    class AppConfig

    CsvDataLoader ..|> BasketSource
    SqliteBasketRepository ..|> BasketRepository
    SqliteAnalyticsQueries ..|> AnalyticsQueries
    SqliteBasketRepository --> DatabaseManager
    SqliteAnalyticsQueries --> DatabaseManager

    ImportService --> BasketSource
    ImportService --> DataCleaner
    ImportService --> BasketRepository
    BasketService --> BasketRepository
    QueryService --> AnalyticsQueries
    BasketAnalytics --> AnalyticsQueries
    AlgorithmService --> BasketRepository
    AlgorithmService *-- CoOccurrenceGraph
    AlgorithmService --> TopKRanker
    VisualisationService --> BasketAnalytics
    ReportExporter --> BasketAnalytics

    ImportService --> ActivityLogger
    BasketService --> ActivityLogger
    AlgorithmService --> ActivityLogger
    DatabaseManager --> AppConfig
```

## Key data flows

### Import and clean

```mermaid
sequenceDiagram
    actor U as Analyst
    participant UI as Streamlit page
    participant IS as ImportService
    participant L as CsvDataLoader
    participant C as DataCleaner
    participant R as SqliteBasketRepository
    participant DB as DatabaseManager
    participant LOG as ActivityLogger

    U->>UI: Load or refresh data
    UI->>IS: run_import()
    IS->>L: load()
    L-->>IS: raw DataFrame (38,765 rows)
    IS->>C: clean(raw)
    C-->>IS: clean DataFrame + CleaningReport
    IS->>DB: transaction()
    IS->>R: upsert members, items, baskets, lines
    alt any write fails
        DB-->>IS: rollback, database unchanged
        IS->>LOG: error(...)
        IS-->>UI: ImportError with reason
    else success
        DB-->>IS: commit
        IS->>LOG: info("import", counts)
        IS-->>UI: CleaningReport
    end
    UI-->>U: Report table and summary counts
```

### Recommendation ("customers who bought this also bought…")

```mermaid
sequenceDiagram
    actor U as Analyst
    participant UI as Recommendations page
    participant AS as AlgorithmService
    participant R as SqliteBasketRepository
    participant G as CoOccurrenceGraph
    participant H as TopKRanker

    U->>UI: Choose item and k
    UI->>AS: recommend(item, k)
    opt graph not built or data changed
        AS->>R: basket_item_sets()
        R-->>AS: one set of items per basket
        AS->>G: add_basket(items) for each basket
    end
    AS->>G: neighbours(item)
    G-->>AS: {neighbour: co-occurrence count}
    AS->>H: top_k(scores, k)
    H-->>AS: k items, highest weight first
    AS-->>UI: items with count and confidence
    UI-->>U: Ranked table and network chart
```

The graph is cached in `AlgorithmService` and rebuilt only when the
repository reports a data version change after an import or a CRUD write.

## Data structures and complexity

Let *B* be the number of baskets, *m* the largest number of distinct items in
a basket, *V* the number of items (167) and *E* the number of item pairs that
appear together.

| Operation | Structure | Time | Space |
|---|---|---|---|
| Build co-occurrence graph | `dict[str, dict[str, int]]` adjacency list | O(B · m²) | O(V + E) |
| Neighbours of an item | adjacency lookup | O(1) to fetch, O(d) to read d neighbours | O(d) |
| Top-k recommendation | bounded min-heap (`heapq`) | O(d log k) | O(k) |
| Top-k items, members, baskets | bounded min-heap | O(n log k) | O(k) |
| Items within h hops | breadth-first search with a `deque` | O(V + E) | O(V) |

The graph is held in memory because it is small (at most 167 nodes) and is
read far more often than it changes. SQLite stays the source of truth.

## Physical view

```mermaid
flowchart LR
    subgraph laptop["Analyst's laptop (Windows, macOS or Linux, Python 3.11+)"]
        browser[Web browser] -- "HTTP on localhost:8501" --> st[Streamlit server<br/>one Python process]
        st --> dbfile[(data/processed/basket.db)]
        st --> raw[(data/raw/Supermarket_dataset_PAI.csv)]
        st --> exports[(outputs/ CSV, XLSX, PNG)]
        st --> logfile[(logs/app.log)]
        cli[python -m basket_analytics.import_data] --> dbfile
    end
```

There is no server, login or network dependency. This matches the single-user
assumption in the requirements.

## Planned code layout

```text
config/settings.toml              paths, database file, log settings, defaults
src/basket_analytics/
    bootstrap.py                  composition root
    config.py                     AppConfig
    logging_setup.py              ActivityLogger
    exceptions.py                 ValidationError, ImportError, NotFoundError
    models/                       dataclasses (Member, Item, Basket, BasketLine, CleaningReport)
    ingestion/                    CsvDataLoader, DataCleaner
    privacy.py                    Pseudonymiser, log redaction
    database/                     DatabaseManager, schema.sql, read-only SQL guard
    repositories/                 ports.py (Protocols), sqlite_basket_repository.py,
                                  sqlite_import_repository.py,
                                  sqlite_analytics_queries.py, query_catalogue.py
    algorithms/                   co_occurrence_graph.py, top_k.py, traversal.py
    services/                     import_service.py, basket_service.py, query_service.py,
                                  analytics.py, algorithm_service.py,
                                  visualisation.py, report_exporter.py
    frontend/                     app.py, state.py, components.py, pages/
    import_data.py                command-line import entry point
tests/
    unit/                         cleaner, graph, top-k, BFS, services with fakes
    integration/                  SQLite repositories against a temporary database
```

## How the design meets the non-functional requirements

| NFR | How the architecture supports it |
|---|---|
| NFR-01 Usability | One page per task; services raise typed exceptions that the UI turns into plain messages. |
| NFR-02 Reliability | `DatabaseManager.transaction()` commits or rolls back as a unit; the UI catches service exceptions and never shows a stack trace. |
| NFR-03 Data integrity | Constraints live in `schema.sql`; `BasketService` also checks for duplicates before writing, so users get a clear message instead of a constraint error. |
| NFR-04 Maintainability | Layers with one-way dependencies; one class per responsibility; the UI never imports `sqlite3`. |
| NFR-05 Security | All SQL sits in the adapters and uses `?` placeholders; the SQL screen uses a read-only connection (`mode=ro`). |
| NFR-06 Performance | Bulk inserts with `executemany` in one transaction; indexes on member, date and item; cached graph and Streamlit caching for read-only results. |
| NFR-07 Efficiency | Algorithms are isolated in `algorithms/` with their complexity in docstrings and in the table above. |
| NFR-08 Scalability | Services depend on Protocols, so a PostgreSQL repository or a chunked CSV loader can be added in `bootstrap.py` without changing services or UI. |
| NFR-09 Testability | Domain and algorithms are pure and tested directly; services are tested with in-memory fakes; adapters are tested against a temporary SQLite file. |
| NFR-10 Configurability | All paths and defaults come from `AppConfig`, which is injected. |
| NFR-11 Readability | Package names follow the basket domain; Ruff checks style and formatting. |
| NFR-12 Portability | `pathlib` paths, the standard library `sqlite3`, and dependencies pinned in `pyproject.toml`. |
| NFR-13 Privacy | Exporters write only dataset fields and derived values; logs record member numbers only when an action needs them. |

## Error handling

Each layer handles errors in a fixed way, so that failures are predictable:

- **Adapters** convert `sqlite3` and file errors into the project's own
  exceptions, so services do not depend on library-specific errors.
- **Services** validate inputs before any write and raise `ValidationError`
  or `NotFoundError`. They log every failure through `ActivityLogger` with the
  operation name.
- **Presentation** catches these exceptions and shows `st.error` with what the
  user must fix (NFR-01). Unexpected exceptions are logged with a traceback and
  shown as a short generic message.

## Alternatives considered

| Option | Why it was not chosen |
|---|---|
| Plain layered monolith without ports | Simpler, but services would depend directly on SQLite classes. That makes NFR-08 harder to meet and forces tests to use a real database. |
| Layered + ports with a thin FastAPI layer | It would show that services can be reused, but it adds code that must be tested and the brief does not ask for an API. Kept as a future extension. |
| Full client-server (FastAPI backend, Streamlit client) | Twice the plumbing, two processes to run, and HTTP marshalling, with no benefit for a single local user. |
| Full hexagonal architecture | Putting ports around the UI and logging adds boilerplate that a small prototype cannot justify. Ports are used only where they pay off, at the data boundary. |
| ETL pipeline with a read-only dashboard | Fast and reproducible, but CRUD (FR-14–FR-17) would make precomputed results stale. The import pipeline idea is kept as one service. |
| Microservices or event-driven design | Far too much operational complexity for one user and a 1 MB dataset. |

## Future AI extensions

The design leaves room for the "AI-ready" direction in the brief without
building it now:

- **API access:** a thin FastAPI adapter could call the same services to
  serve recommendations to other systems.
- **Model-based recommenders:** a new `Recommender` Protocol would let
  association rules (Apriori or FP-Growth), matrix factorisation or embeddings
  sit beside the co-occurrence graph and be compared on the same data.
- **Feature export:** `ReportExporter` could write member-level and
  basket-level feature tables (frequency, recency, basket size, item vectors)
  for machine-learning experiments.
- **Larger data:** a PostgreSQL repository and a chunked loader could be added
  through the existing ports.

## Decision log

| ID | Decision | Reason |
|---|---|---|
| AD-01 | Layered architecture with ports at the data boundary | Clear separation of concerns for assessment and reflection, and loose coupling where it matters most. |
| AD-02 | Streamlit for the presentation layer | Fast to build data screens and charts in Python; meets FR-34 in one process. |
| AD-03 | SQLite with the standard `sqlite3` module, no ORM | Shows SQL skills directly (LO3); zero setup; enough for the dataset size. |
| AD-04 | pandas only in ingestion, analytics and export | Fits vectorised cleaning and tabular output; domain models stay plain dataclasses. |
| AD-05 | In-memory co-occurrence graph rebuilt on data change | Small graph, frequent reads; SQLite remains the single source of truth. |
| AD-06 | Composition root in `bootstrap.py` | One place to swap implementations and to build test configurations. |
| AD-07 | Bulk loading moved to its own `ImportRepository` port (`SqliteImportRepository`), separate from `BasketRepository` | Bulk load has different transaction, audit and idempotency rules from single-record CRUD. See [03_database_design.md](03_database_design.md). |
| AD-08 | Predefined queries kept in `repositories/query_catalogue.py` instead of `database/queries.sql` | Each query's parameter types and limits sit next to its SQL and are validated before binding. |
| AD-09 | Member numbers pseudonymised with HMAC-SHA256 (`member_key`) in every privacy-safe view, export and audit record | Data protection by design (NFR-13); a plain hash of a 4-digit number could be reversed. |
| AD-10 | Schema extended from 4 to 12 tables: categories, item aliases, a calendar dimension and import lineage, alongside import history and the audit log; users and roles deliberately left out | Supports category, weekday and lineage analysis and synonym handling; no authentication exists, so a users table would be decoration. See [03_database_design.md](03_database_design.md). |
| AD-11 | Services layer built as designed, with three additions: `AnalyticsQueries.all_lines` (unpaged, pseudonymised) for heap comparisons and exports, a `largest_baskets` catalogue query so every heap ranking has an SQL twin, and `ActivityLogger` in `logging_setup.py` beside the redacting handler | Keeps the heap vs SQL check exact (same tie order) and keeps all logging rules in one module. See [04_services_and_algorithms.md](04_services_and_algorithms.md). |
| AD-12 | Exports neutralise spreadsheet formulas and restrict file names to `[A-Za-z0-9_-]`; charts use the matplotlib object API on the `Agg` backend | Item names come from an external file (CSV injection risk); file names come from users (path traversal); `pyplot` global state is unsafe across Streamlit sessions. |
| AD-13 | Dashboard pages are functions registered with `st.navigation`, sharing one `AppServices` per process through `st.cache_resource`; the entry point is `app.py` at the repository root | Pages are plain functions, so `AppTest` can run each page alone; one cached set of services avoids reopening the database on every rerun. See [05_dashboard.md](05_dashboard.md). |
