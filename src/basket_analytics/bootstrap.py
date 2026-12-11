"""Composition root: builds every object once and wires them together (AD-06).

This is the only module that names concrete adapters (SQLite, CSV). Services
receive them through their ports, so a test or a future PostgreSQL backend
can swap them here without touching services or the user interface.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from basket_analytics.config import AppConfig, config_path
from basket_analytics.database import DatabaseManager
from basket_analytics.ingestion import CsvDataLoader, DataCleaner
from basket_analytics.logging_setup import ActivityLogger, configure_logging
from basket_analytics.privacy import Pseudonymiser, load_or_create_key
from basket_analytics.repositories import (
    SqliteAnalyticsQueries,
    SqliteBasketRepository,
    SqliteImportRepository,
)
from basket_analytics.services import (
    AlgorithmService,
    BasketAnalytics,
    BasketService,
    ForecastService,
    ImportService,
    InsightService,
    QueryService,
    ReportExporter,
    VisualisationService,
)


@dataclass(frozen=True)
class AppServices:
    config: AppConfig
    database: DatabaseManager
    pseudonymiser: Pseudonymiser
    imports: ImportService
    baskets: BasketService
    queries: QueryService
    analytics: BasketAnalytics
    algorithms: AlgorithmService
    forecasts: ForecastService
    insights: InsightService
    charts: VisualisationService
    exports: ReportExporter

    def health(self) -> dict[str, object]:
        """Integrity and data quality checks for the dashboard."""
        return self.database.check_integrity()

    def close(self) -> None:
        self.database.close()


def build_services(config: AppConfig | None = None, today: date | None = None) -> AppServices:
    config = config or AppConfig.load(config_path())
    configure_logging(config)
    activity = ActivityLogger()

    database = DatabaseManager(config.database, config.busy_timeout_ms)
    database.create_schema(
        min_group_size=config.min_group_size,
        min_purchase_date=config.min_purchase_date.isoformat(),
    )
    pseudonymiser = Pseudonymiser(load_or_create_key(config.pseudonym_key))

    basket_repo = SqliteBasketRepository(database, pseudonymiser, config.max_limit)
    queries = SqliteAnalyticsQueries(
        database,
        default_limit=config.default_limit,
        max_limit=config.max_limit,
        read_only_max_rows=config.read_only_max_rows,
        read_only_timeout_ms=config.read_only_timeout_ms,
    )
    cleaner = DataCleaner(
        min_date=config.min_purchase_date,
        today=today,
        date_format=config.date_format,
        max_item_name_length=config.max_item_name_length,
    )
    imports = ImportService(
        CsvDataLoader(Path(config.raw_csv), config.max_file_megabytes),
        cleaner,
        SqliteImportRepository(database, pseudonymiser),
        activity,
    )
    analytics = BasketAnalytics(queries, activity)
    algorithms = AlgorithmService(basket_repo, queries, activity)
    forecasts = ForecastService(basket_repo, queries, activity)
    return AppServices(
        config=config,
        database=database,
        pseudonymiser=pseudonymiser,
        imports=imports,
        baskets=BasketService(basket_repo, activity),
        queries=QueryService(queries, activity),
        analytics=analytics,
        algorithms=algorithms,
        forecasts=forecasts,
        insights=InsightService(analytics, forecasts, activity),
        charts=VisualisationService(analytics, algorithms, config.output_dir, activity),
        exports=ReportExporter(analytics, queries, config.output_dir, activity),
    )
