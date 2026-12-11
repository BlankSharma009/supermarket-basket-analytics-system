# Dashboard Design

The Streamlit dashboard is the presentation layer of
[02_architecture.md](02_architecture.md). It meets FR-34 (one place to load
data, view cleaned records, run SQL, filter, edit, analyse, run the
algorithms, view charts and export) and NFR-01 (usability). It sits on top of
the services described in
[04_services_and_algorithms.md](04_services_and_algorithms.md).

Every screenshot below was taken from the running app on the full
`Supermarket_dataset_PAI.csv`.

## Running it

```text
python -m pip install -e ".[dev]"
python -m basket_analytics.import_data      # optional: load the CSV first
streamlit run app.py
```

The app opens at <http://localhost:8501>. Another settings file can be used
by setting `BASKET_CONFIG=path/to/settings.toml` (the tests do this to use a
temporary database).

## Structure

```text
app.py                               entry point (adds src/ to the path if needed)
src/basket_analytics/frontend/
    app.py                           page setup, theme, sidebar and next-step footer
    navigation.py                    page list, suggested flow, quick links between pages
    theme.py                         colour palette and stylesheet (shared with the charts)
    assets/                          logo and tab icon (SVG)
    state.py                         one AppServices per server process (st.cache_resource)
    components.py                    error display, tables, charts, CSV downloads
    pages/
        overview.py                  KPIs, top recommendations, trends, data pipeline and quality
        data_import.py               run an import, cleaning report, rejected rows, checks
        records.py                   basket and item CRUD, categories, aliases, erasure
        search.py                    combined filters, paging, filtered analytics, CSV
        sql.py                       predefined queries with parameter forms, own SQL
        analytics.py                 items, members, trends, sizes, pairs, repeats
        forecast.py                  backtested demand forecast, outlook, seasonality
        recommendations.py           also bought, BFS, shortest path, network, heap vs SQL
        exports.py                   Excel report, chart pack, activity log
```

Design rules, checked by `tests/unit/test_layer_boundaries.py`:

- Pages import services, models and exceptions only. They never import
  `sqlite3`, the database package, repositories, ingestion or algorithms.
  Every value a user types reaches a service, which validates it.
- `components.guarded()` wraps every action. Validation, not-found and
  database errors show the service's own message, which says what to fix. A
  concurrent change shows a "reload and try again" warning. Any other error
  is logged with its traceback, and the user sees a short message, never a
  stack trace.

## Pages

| Page | What the user can do | Requirements |
|---|---|---|
| Overview | Executive landing page: KPIs for the latest 12 months with year-on-year change and monthly sparklines, top two recommendations, monthly trend and top items, the data pipeline (raw CSV rows, rejected, duplicates merged, names standardised, lines analysed), dataset totals and integrity checks | FR-20, FR-24 |
| Data import | Merge or replace import (replace needs a ticked confirmation), cleaning report, rejected rows by reason, integrity checks, download of cleaned data (pseudonymised) | FR-01 to FR-10 |
| Records | Find a basket by id or code; add, re-quantify, replace and remove items; correct member or date; delete a basket; create a basket with several items; list a member's baskets; change item categories; add aliases; erase a member | FR-11 to FR-17 |
| Search | Member, item text, category, date range, year, month, weekday, basket size and item frequency filters, combined; sort; page; CSV of all matches; charts and tables for the filtered subset | FR-18, FR-28, FR-35 |
| SQL queries | Every predefined query with a form built from its parameter types; free read-only SQL with examples | FR-19 |
| Analytics | Top and least items, active members, monthly and daily trends, basket sizes, item pairs with support, confidence and lift, repeat purchases, categories and weekdays, each with CSV download | FR-21 to FR-27, FR-33 |
| Forecast | Baskets per week or month, overall or for one item or category; six models backtested on the latest periods, best one used, with 80% and 95% intervals; model comparison; rising and falling items and categories; seasonal profile | — |
| Recommendations | Prioritised action plan drawn from the data (demand, basket size, stock, cross-sell, layout, loyalty, staffing, seasonality, range); also-bought ranked by lift, count or confidence; BFS neighbourhood; shortest chain between items; most connected items; item network (product focus and category focus: the chosen product or category in the centre, its strongest partners around it, each link labelled with shared baskets and lift, coloured by lift band, partners coloured by food group, links between partners shown faintly; pair matrix of lift or shared baskets for the top items; links table and CSV); heap vs SQL benchmark (repeated timings, speed-up, scaling with k, side-by-side results) | FR-26, FR-29 to FR-32 |
| Reports and exports | Excel report, all charts as PNG (zip), the last 40 lines of the activity log | FR-35 to FR-37 |

## Data scope and product shell

Every analysis page shows the same scope chips in its header: **Cleaned data
only**, the number of baskets and lines analysed, the period covered and the
import run they came from. The sidebar repeats them under the navigation, and
every page ends with a product footer (name, MVP version, privacy note).

"Cleaned data only" is enforced in the query layer, not just stated: every
predefined analytical query in `repositories/query_catalogue.py` starts from
`basket_items` (the cleaned, de-duplicated lines) and inner-joins outwards.
Rejected CSV rows never reach the database, and empty baskets, catalogue items
nobody bought and members without baskets are left out of every count, share
and denominator (support and lift included). They are still reported, as
integrity checks on the overview. `test_analysis_uses_only_cleaned_lines`
adds such rows and checks that no figure changes.

Tables show readable headers (`basket_share_pct` becomes "Basket share %")
through `column_config`; the data and CSV downloads keep the original names.

## Screenshots

### Overview

![Overview](images/dashboard/01_overview.png)

### Data import

![Data import](images/dashboard/02_import.png)

### Records

The basket and its lines are shown with their row versions. Each edit sends
the version that was on screen, so a change made meanwhile in another
browser tab is refused rather than overwritten.

![Records](images/dashboard/03_records.png)

### Search

Members are shown as pseudonyms unless "Show member numbers" is switched on.

![Search](images/dashboard/04_search.png)

![Analytics for a search](images/dashboard/05_search_analytics.png)

### SQL queries

![SQL](images/dashboard/06_sql.png)

### Analytics

![Item pairs](images/dashboard/07_analytics_pairs.png)

### Forecast

Six models are backtested on the last six months; the most accurate one
produces the forecast, with 80% and 95% prediction intervals.

![Forecast](images/dashboard/13_forecast.png)

![Model comparison](images/dashboard/14_forecast_models.png)

### Recommendations and the item graph

The default ranking is by lift with a minimum of 20 shared baskets, because
ranking by count only repeats the most popular items (see
[04_services_and_algorithms.md](04_services_and_algorithms.md#recommendations-fr-26-fr-30)).

![Action plan](images/dashboard/15_action_plan.png)

![Recommendations](images/dashboard/08_recommendations.png)

![Graph exploration](images/dashboard/09_graph.png)

![Network chart](images/dashboard/10_network.png)

![Heap vs SQL](images/dashboard/11_heap_vs_sql.png)

### Reports and exports

![Exports](images/dashboard/12_exports.png)

## Privacy in the interface

- Outside **Records**, members appear only as `member_key` pseudonyms. Search
  shows member numbers only when the user switches them on, and every
  download (search results, cleaned data, the report) is pseudonymised.
- Free SQL runs on a read-only connection whose authorizer blanks
  `member_number` and basket codes, so it cannot be used to list members.
- Erasing a member requires typing the number twice and ticking a box.
- The activity log shown on the exports page contains no member numbers;
  the tests check this.

## Usability choices (NFR-01)

- Every input has a label and a sensible default: top 10, k = 5, the 2015
  date range for daily activity, a minimum of 20 shared baskets for lift.
- Destructive actions (replace import, remove item, delete basket, erase
  member) need an explicit confirmation.
- Forms group related inputs, so a page reruns once per submission, not on
  every keystroke.
- Item pickers list existing items but also accept a new name, which the
  service creates.
- Long-running steps show a spinner. The network chart, the slowest to draw,
  is cached as a PNG and rebuilt only when the data changes.
- The theme uses the same blue as the charts (`.streamlit/config.toml`).

## Concurrency

All browser sessions share one `AppServices` object, and so one database
connection, through `st.cache_resource`. This is safe because writes run
inside `BEGIN IMMEDIATE` transactions under the database manager's lock,
reads are single statements, and the co-occurrence graph is rebuilt under
its own lock. When the cache is cleared, `on_release` closes the connection.
For many concurrent users, the next step would be one connection per session
or a server database (see the future extensions in the architecture
document).

## Tests

`tests/frontend/test_dashboard.py` runs every page headless with Streamlit's
`AppTest` against a small temporary database:

- Every page renders without errors on loaded data, and the main pages also
  render on an empty database.
- The entry script builds the navigation.
- Import runs from the page; replace without confirmation is refused.
- Finding a basket by code and adding an item works; deleting without
  confirmation is refused; a bad member number shows a message, not a crash.
- Search finds the expected lines and shows pseudonyms only.
- Own SQL refuses `DELETE`, and member numbers come back empty.
- A predefined query runs with its parameters.
- Heap and SQL results match on the page.
- Analytics tables never contain member numbers.
- The Excel report is written.

The first version of the search page crashed when it showed the active
filters, because `LineFilter.active_criteria` is a count, not a list of
names. The page test found it, and `guarded()` meant the user would have seen
a short message rather than a traceback. The page now lists the filled-in
fields.

## Known limitations

- The dashboard imports the configured CSV only; it has no file upload. An
  upload would need size and type checks and a temporary file, and is a
  possible extension.
- It has no login. The requirements have no users or roles (see AD-10), so
  the dashboard is meant to run locally for one analyst.
