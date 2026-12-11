# Services and Algorithms Design

This document describes the application layer that sits between the data
layer ([03_database_design.md](03_database_design.md)) and the Streamlit
dashboard. It covers requirements FR-20 to FR-37 (except the dashboard
itself, FR-34) and NFR-06, NFR-07, NFR-09 and NFR-13 from
[01_requirements.md](01_requirements.md), and it implements the service and
domain layers of [02_architecture.md](02_architecture.md).

Every figure below was measured on the real `Supermarket_dataset_PAI.csv`
(38,006 cleaned lines, 14,963 baskets, 167 items). The tests in
`tests/integration/test_real_dataset_algorithms.py` repeat the checks
whenever the file is present.

## Layer overview

```text
Streamlit dashboard (next layer)        import_data.py (command line)
              \                                  /
               +------- bootstrap.build_services -+
                                 |
  services/  ImportService  BasketService  QueryService  BasketAnalytics
             AlgorithmService  VisualisationService  ReportExporter
                 |                    |
  algorithms/  CoOccurrenceGraph, top_k, bfs_neighbourhood, shortest_path
                 |
  repositories/ports.py   BasketSource, BasketRepository, ImportRepository,
                          AnalyticsQueries  (Protocols)
                 |
  repositories/sqlite_*, ingestion/csv_loader  (adapters, named only in bootstrap.py)
```

Rules, each checked by `tests/unit/test_layer_boundaries.py`:

- `algorithms/` imports only the Python standard library. It has no SQL,
  pandas, file or network access, so every algorithm can be tested with
  plain lists.
- `services/` imports repository **ports**, never the SQLite adapters or the
  database package. Only `bootstrap.py` names concrete classes, so a test or a
  future PostgreSQL backend changes one file (NFR-08).
- Only `database/` and `repositories/` import `sqlite3`.

## Services

| Service | Responsibility | Requirements |
|---|---|---|
| `ImportService` | Load, clean and store the CSV in one transaction; export the cleaned data (pseudonymised by default from the CLI) | FR-01 to FR-10 |
| `BasketService` | Validate form input and run CRUD; delete and erase need `confirm=True`; multi-item basket creation is all or nothing | FR-11 to FR-17 |
| `QueryService` | Turn form values into a validated `LineFilter`, paged search with total count, named queries, read-only SQL | FR-18, FR-19 |
| `BasketAnalytics` | Summary, top and least items, members, trends, basket sizes, pairs, repeat purchases, categories, weekdays; any of them for a filtered subset; headline KPIs (latest 12 months vs the 12 before) and the provenance of the last import. Every figure covers cleaned basket lines only | FR-20 to FR-28 |
| `AlgorithmService` | Owns the cached co-occurrence graph (and a category-level graph built with the same class); recommendations, BFS, shortest path, most connected items, focus graphs for an item or category, pair matrix, heap vs SQL comparisons | FR-26, FR-29 to FR-32 |
| `VisualisationService` | Seven report charts as matplotlib figures, saved as PNG | FR-33, FR-36 |
| `ReportExporter` | CSV export of any table or filtered lines, Excel report with one sheet per table | FR-35 |
| `ActivityLogger` | One structured log line per action or failure, without member numbers | FR-37 |

### Input handling

The dashboard passes the loose values that form widgets produce (text,
numbers, blanks). `services/_parsing.py` turns them into typed values or
raises `ValidationError` with a message the user can act on, for example
"Quantity must be at most 999." Dates are accepted as `2015-07-21`,
`21-07-2015` or `21/07/2015`, and impossible dates such as 31 February are
refused. `QueryService.build_filter` rejects unknown field names, so a crafted
form key cannot reach the query layer.

### All-or-nothing basket creation

The repository commits each CRUD call on its own. When `create_basket` is
given a list of items and one of them fails validation, the service deletes
the new basket again before re-raising, so the user never sees a half-built
basket. Repeated items in the list (in any case or spacing) are added once
with a summed quantity, matching the import rule for duplicate rows.

### Activity logging

`ActivityLogger.record("recommend", item="whole milk", k=5, ...)` writes
`recommend item=whole milk k=5 ...` at INFO. `failure()` writes at WARNING
with the error type and message, and `unexpected()` writes at ERROR with the
traceback. Call sites pass ids, counts and names only. `erase_member` logs how
many baskets were removed, not whose. Free-form SQL is logged by length only,
because its text could contain anything. The redacting filter from
`privacy.py` remains as a second line of defence. Tests assert that member
numbers never appear in the log.

## Algorithms and complexity

Notation: B baskets, m the largest number of distinct items in one basket
(10 here), V items (167), E item pairs seen together (6,260), d the number of
neighbours of an item, n candidates for a ranking, k results.

### Co-occurrence graph (FR-29)

A dictionary of dictionaries: `adjacency[a][b] == adjacency[b][a] ==` the
number of baskets containing both. A second dictionary counts the baskets
containing each item, which supplies the denominators for confidence and lift.

| Operation | Time | Space |
|---|---|---|
| Build from B baskets | O(B · m²) | O(V + E) |
| Edge weight, degree, contains | O(1) average | O(1) |
| Neighbours of an item | O(d) | O(d) |
| Weighted degree | O(d) | O(1) |
| Support, confidence, lift of one edge | O(1) | O(1) |

An adjacency matrix would need V² = 27,889 cells for 6,260 edges, 45 % full,
so a matrix would also be reasonable here. The adjacency list was chosen
because it stays O(V + E) when the catalogue grows to thousands of items,
where real basket graphs become very sparse.

Build time on the full dataset: about 60 ms. The graph is cached and rebuilt
only when `BasketRepository.data_version()` changes (a cheap query over row
counts, row versions and the last audit id), so imports and CRUD changes are
picked up automatically and SQLite stays the single source of truth (AD-05).
A lock prevents two dashboard sessions from building it at the same time.

### Bounded-heap top-k (FR-30, FR-32)

`top_k(pairs, k)` keeps a min-heap of at most k entries. Each new candidate is
compared with the worst entry kept so far and replaces it only if it is
better.

| Approach | Time | Space |
|---|---|---|
| Sort everything, take k | O(n log n) | O(n) |
| Bounded heap (`top_k`) | O(n log k) | O(k) |
| `heapq.nlargest` | O(n log k) | O(k) |

`heapq.nlargest` was not used because its tie order is not defined in a way
that matches SQL. `top_k` breaks ties by ascending key, which reproduces
`ORDER BY score DESC, key ASC LIMIT k` exactly, so the heap and SQL results can
be compared for equality rather than "roughly the same". Scores can be tuples,
for example `(baskets, lines)` for members. A property-style test checks the
result against a full sort on 20 random inputs with many ties.

### Breadth-first search (FR-31)

`bfs_neighbourhood(graph, item, max_hops, min_weight)` lists the items within
h hops, and `shortest_path` returns the fewest-hop chain between two items.
Both use `collections.deque` and visit each node and edge at most once:
O(V + E) time, O(V) space.

`min_weight` matters on this data. Whole milk has 155 neighbours out of 166
possible items, so with no threshold almost everything is one hop away and
BFS says nothing useful. With `min_weight=50` (pairs seen in at least 50
baskets) whole milk has 28 neighbours, and two hops still reach only those 28:
the strong part of the graph is one tight cluster of popular items.

## Heap versus SQL (FR-32)

Median of 5 runs on the full dataset, in milliseconds. Every comparison
returned exactly the same ranking as SQL for k = 1, 10 and 100.

| Ranking | k | Heap | SQL | Match |
|---|---|---|---|---|
| Items by baskets containing them | 10 | 0.08 | 59.4 | yes |
| Items by baskets containing them | 100 | 0.13 | 47.9 | yes |
| Members by baskets, then lines | 10 | 10.4 | 22.4 | yes |
| Members by baskets, then lines | 100 | 10.4 | 22.3 | yes |
| Baskets by distinct items | 10 | 3.1 | 16.7 | yes |
| Baskets by distinct items | 100 | 3.3 | 17.5 | yes |

How to read this fairly:

- The heap times exclude fetching the data. For items, the counts already sit
  in the cached graph; for members and baskets, the lines are fetched once
  before timing starts. The SQL times include scanning and aggregating the
  tables. The comparison shows that once data is in memory, ranking it is
  very cheap, not that Python is faster than SQLite.
- For a single ranking, SQL is the better choice: it needs no extra memory
  and the database already has the indexes. The heap pays off when the same
  in-memory structure answers many questions, which is the case for the
  recommendation screen.
- k barely changes either time at this size, as expected: log k grows from
  3.3 to 6.6, and n is the larger factor.

## Recommendations (FR-26, FR-30)

`AlgorithmService.recommend(item, k, rank_by, min_together)` ranks the
neighbours of an item with `top_k`. Item names go through the repository
first, so "Whole Milk", "whole milk " and a registered alias all resolve to
the same item.

Results for "whole milk":

| Rank by | Top results (baskets together, lift) |
|---|---|
| `count` | other vegetables (222, 0.77), rolls/buns (209, 0.80), soda (174, 0.76), yogurt (167, 0.82), sausage (134, 0.94) |
| `lift`, `min_together=20` | semi-finished bread (25, 1.11), detergent (21, 1.03), ham (41, 1.01), bottled beer (107, 1.00), candy (32, 0.94) |

Findings for the reflective report:

- **Count rankings are popularity rankings.** Every one of the top five by
  count has lift below 1: customers who buy whole milk buy those items
  slightly *less* often than average. They appear because they are in many
  baskets, not because of an association. This is consistent with the small
  baskets (mean 2.54 items) noted in the database design.
- **Confidence gives the same order as count.** For a fixed source item,
  confidence is `together / baskets(source)`, and the denominator is the same
  for every candidate, so ranking by confidence cannot differ from ranking by
  count. The option is kept because the value itself is meaningful to show,
  and a test documents the equivalence.
- **Lift needs a support threshold.** Without `min_together`, pairs seen once
  or twice with rare items get very high lift by chance. A threshold of 20
  baskets removes them; the highest remaining lift is only 1.11, which says
  this dataset has weak associations overall. That is a finding, not a bug.
- Ties are broken by the number of baskets together, then by name, so results
  never change between runs.

## Charts (FR-33, FR-36)

`VisualisationService` builds matplotlib figures with the object API
(`Figure`, not `pyplot`), so charts are safe to build from several dashboard
sessions at once and are never shown in a window by accident. The service
uses the `Agg` backend.

| File | Chart |
|---|---|
| `top_items.png` | Horizontal bar chart, top items by baskets |
| `monthly_trend.png` | Line chart, baskets per month |
| `active_members.png` | Bar chart, most active members (pseudonyms only) |
| `basket_sizes.png` | Histogram of distinct items per basket |
| `categories.png` | Bar chart, baskets per product category |
| `weekdays.png` | Bar chart, baskets per weekday |
| `co_occurrence_network.png` | Circular network of the top 15 items; node area shows baskets, edge width shows shared baskets (edges with at least 50) |

Charts are saved to `<output_dir>/charts/<name>.png`. Names must match
`[A-Za-z0-9_-]{1,64}`, so a name like `../evil` is refused before any file
is opened.

## Exports (FR-35)

- `export_frame` and `export_result` write a CSV; `export_filtered_lines`
  writes the lines matching a filter with `member_key` instead of the member
  number (NFR-13); `export_report` writes one Excel workbook with ten sheets.
- **Path safety:** the same name pattern as charts, plus a check that the
  resolved path is still inside `<output_dir>/exports`.
- **Formula injection (CSV injection):** a cell that starts with `=`, `+`,
  `-`, `@`, a tab or a carriage return can run as a formula when the file is
  opened in Excel. `neutralise_formulas` prefixes such text with `'` in every
  CSV and Excel export. Item names come from an external file, so this is a
  real risk, not a theoretical one.

**Bug found by testing.** The first version of `neutralise_formulas` only
cleaned columns whose dtype was `object`. pandas 3 stores text in a new `str`
dtype, so on the installed pandas 3.0.5 the function silently did nothing and
`=HYPERLINK(...)` reached the CSV unchanged. The unit test written for the
protection failed, and the check now accepts both dtypes. This is a good
example of why a security control needs its own test: the code looked right
and ran without errors.

## Composition root and command line

`bootstrap.build_services(config)` reads the configuration, sets up logging,
creates the schema if needed, loads or creates the pseudonym key, and wires
every adapter into every service. It returns an `AppServices` object that the
dashboard will keep for the session.

```text
python -m basket_analytics.import_data                 # merge the configured CSV
python -m basket_analytics.import_data --replace       # rebuild from scratch
python -m basket_analytics.import_data --export-cleaned --charts --report
```

Exit codes: 0 success, 1 data or import error (for example a missing CSV),
2 configuration error.

## Tests

| File | What it checks |
|---|---|
| `tests/unit/test_algorithms.py` | Graph counts, symmetry, repeats in a basket, empty and single-item baskets, unknown items, support/confidence/lift; `top_k` against a full sort with ties, tuple scores, k edge cases; BFS hops, thresholds, components; shortest path and its tie order |
| `tests/unit/test_layer_boundaries.py` | Algorithms use only the standard library; services use ports, not adapters |
| `tests/integration/test_services.py` | CRUD validation, confirmation, rollback of failed basket creation, log privacy; filter parsing and injection attempts; filtered analytics; graph cache rebuild; alias resolution; heap vs SQL; chart and export path safety; formula neutralising; Excel sheets |
| `tests/integration/test_bootstrap_and_cli.py` | Wiring end to end; CLI outputs, pseudonymised cleaned CSV, exit codes 0, 1, 2 |
| `tests/integration/test_real_dataset_algorithms.py` | Graph size and build time, heap equals SQL for k = 1, 10, 100, whole milk recommendations (skipped without the CSV) |

## Known limitations

- The graph is rebuilt in full after any change. At 60 ms this is fine; for a
  much larger dataset an incremental update (add or remove one basket's pairs)
  would be the next step, and `add_basket` already has the shape for it.
- `data_version()` detects changes made through this application. A change
  made directly in the database file with another tool that leaves counts,
  row versions and the audit log untouched would not be detected; the audit
  triggers make that unlikely.
- Recommendations use pairs only. Rules with several items on the left
  (Apriori, FP-Growth) are listed as a future extension in the architecture
  document.
