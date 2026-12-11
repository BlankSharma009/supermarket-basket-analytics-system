"""Forecasts, the action plan and the heap benchmark on the real file (skipped without it)."""

from __future__ import annotations

from datetime import date

import pytest

from basket_analytics.database import DatabaseManager
from basket_analytics.exceptions import ValidationError
from basket_analytics.ingestion import CsvDataLoader, DataCleaner
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.privacy import Pseudonymiser
from basket_analytics.repositories import (
    SqliteAnalyticsQueries,
    SqliteBasketRepository,
    SqliteImportRepository,
)
from basket_analytics.services import (
    AlgorithmService,
    BasketAnalytics,
    ForecastService,
    InsightService,
)
from tests.integration.test_real_dataset import DATASET

pytestmark = [
    pytest.mark.dataset,
    pytest.mark.skipif(not DATASET.exists(), reason="Supermarket_dataset_PAI.csv not in data/raw/"),
]


@pytest.fixture(scope="module")
def wired(tmp_path_factory):
    raw = CsvDataLoader(DATASET).load()
    clean = DataCleaner(today=date(2026, 12, 9)).clean(raw.frame)
    db = DatabaseManager(tmp_path_factory.mktemp("real") / "basket.db")
    db.create_schema()
    pseudonymiser = Pseudonymiser(b"k" * 32)
    SqliteImportRepository(db, pseudonymiser).store(clean, raw.source.name, raw.source.sha256)
    repo, queries, activity = (
        SqliteBasketRepository(db, pseudonymiser),
        SqliteAnalyticsQueries(db),
        ActivityLogger(),
    )
    forecasts = ForecastService(repo, queries, activity)
    analytics = BasketAnalytics(queries, activity)
    yield {
        "forecasts": forecasts,
        "insights": InsightService(analytics, forecasts, activity),
        "algorithms": AlgorithmService(repo, queries, activity),
    }
    db.close()


def test_series_keeps_only_complete_periods(wired):
    months = wired["forecasts"].series("month")
    weeks = wired["forecasts"].series("week")
    assert len(months) == 24 and months["baskets"].sum() == 14963
    # 2014-01-01 is a Wednesday, so the first part-week is dropped
    assert weeks["period"].iloc[0].date() == date(2014, 1, 6)
    assert (weeks["period"].dt.day_of_week == 0).all()


def test_forecast_picks_the_lowest_error_model_and_brackets_it(wired):
    result = wired["forecasts"].forecast("month", 6)
    assert result.model == result.backtest.iloc[0]["model"]
    assert result.backtest["chosen"].sum() == 1
    f = result.forecast
    assert len(f) == 6 and f["period"].iloc[0].date() == date(2016, 1, 1)
    assert (f["lo95"] <= f["lo80"]).all() and (f["lo80"] <= f["forecast"]).all()
    assert (f["forecast"] <= f["hi80"]).all() and (f["hi80"] <= f["hi95"]).all()
    assert result.stats["accuracy_pct"] > 80


def test_item_forecast_and_validation(wired):
    result = wired["forecasts"].forecast("week", 8, "item", "whole milk", model="Naive")
    assert result.model == "Naive" and result.target == "whole milk"
    with pytest.raises(ValidationError):
        wired["forecasts"].forecast("month", 13)
    with pytest.raises(ValidationError):
        wired["forecasts"].forecast("month", 3, "item", "no such item")


def test_outlook_labels_trends(wired):
    frame = wired["forecasts"].outlook("month", 3, "item", 10)
    assert len(frame) == 10
    assert set(frame["trend"]) <= {"Rising", "Stable", "Falling"}
    assert list(frame["change %"]) == sorted(frame["change %"], reverse=True)


def test_action_plan_is_prioritised_and_evidenced(wired):
    plan = wired["insights"].action_plan()
    assert len(plan) >= 6
    order = {"High": 0, "Medium": 1, "Low": 2}
    assert [order[i.priority] for i in plan] == sorted(order[i.priority] for i in plan)
    assert all(i.action and i.evidence for i in plan)
    assert {"Demand", "Basket growth", "Cross-sell"} <= {i.area for i in plan}


def test_benchmark_runs_every_ranking_and_they_match(wired):
    runs = wired["algorithms"].benchmark(10, 2)
    assert len(runs) == 6 and all(r.matches for r in runs)
    scaling = wired["algorithms"].scaling([1, 50], 1)
    assert [r.k for r in scaling] == [1, 50]
    with pytest.raises(ValidationError):
        wired["algorithms"].benchmark(10, 51)
