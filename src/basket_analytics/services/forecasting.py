"""Demand forecasting: baskets per week or month, overall or for one item or category.

The series is built from the pseudonymised basket lines: the value of a period
is the number of distinct baskets in it (that contain the item or category,
when one is chosen). Periods only partly covered by the data (the first and
last week, for example) are dropped so they do not look like a slump.

Six simple, explainable models compete. Each is fitted on the series minus
its last ``horizon`` periods and scored on those held-back periods
(a backtest). The model with the lowest mean absolute error wins, is refitted
on the whole series and produces the forecast. Prediction intervals are
empirical: they come from the winner's backtest errors and widen with the
forecast step.

Pandas and numpy are used here rather than in ``algorithms`` because the
algorithms package is kept to the standard library.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd

from basket_analytics.exceptions import ValidationError
from basket_analytics.logging_setup import ActivityLogger
from basket_analytics.models import LineFilter
from basket_analytics.repositories.ports import AnalyticsQueries, BasketRepository

Granularity = Literal["week", "month"]
Target = Literal["all", "item", "category"]

SEASON = {"week": 52, "month": 12}
MAX_HORIZON = {"week": 26, "month": 12}
Z80, Z95 = 1.2816, 1.96

MODEL_NOTES = {
    "Naive": "Next periods equal the last observed period.",
    "Moving average": "Mean of the most recent periods (3 months or 4 weeks).",
    "Seasonal naive": "Each period equals the same period one year earlier.",
    "Linear trend": "Straight line fitted by least squares.",
    "Damped Holt": "Exponential smoothing of level and a trend that fades out.",
    "Trend + seasonality": "Linear trend plus an average seasonal profile.",
}


# -- models: train (1-D array), horizon, season length -> forecast array ------------------


def _naive(y: np.ndarray, h: int, m: int) -> np.ndarray:
    return np.repeat(y[-1], h).astype(float)


def _moving_average(y: np.ndarray, h: int, m: int) -> np.ndarray:
    window = 3 if m == 12 else 4
    return np.repeat(y[-window:].mean(), h).astype(float)


def _seasonal_naive(y: np.ndarray, h: int, m: int) -> np.ndarray:
    last_season = y[-m:]
    return np.array([last_season[i % m] for i in range(h)], dtype=float)


def _linear_trend(y: np.ndarray, h: int, m: int) -> np.ndarray:
    t = np.arange(len(y))
    slope, intercept = np.polyfit(t, y, 1)
    return intercept + slope * np.arange(len(y), len(y) + h)


def _damped_holt(y: np.ndarray, h: int, m: int) -> np.ndarray:
    """Damped-trend Holt smoothing; parameters chosen by in-sample one-step error."""
    best: tuple[float, float, float] | None = None
    best_sse = np.inf
    for alpha in (0.1, 0.2, 0.3, 0.5, 0.7, 0.9):
        for beta in (0.01, 0.05, 0.1, 0.2):
            for phi in (0.8, 0.9, 0.98):
                level, trend, sse = y[0], y[1] - y[0], 0.0
                for value in y[1:]:
                    predicted = level + phi * trend
                    sse += (value - predicted) ** 2
                    new_level = alpha * value + (1 - alpha) * predicted
                    trend = beta * (new_level - level) + (1 - beta) * phi * trend
                    level = new_level
                if sse < best_sse:
                    best_sse, best = sse, (level, trend, phi)
    assert best is not None
    level, trend, phi = best
    damping = np.cumsum(phi ** np.arange(1, h + 1))
    return level + damping * trend


def _trend_seasonal(y: np.ndarray, h: int, m: int) -> np.ndarray:
    """Linear trend plus the mean residual for each position in the season."""
    t = np.arange(len(y))
    slope, intercept = np.polyfit(t, y, 1)
    residual = y - (intercept + slope * t)
    profile = np.zeros(m)
    for position in range(m):
        values = residual[position::m]
        profile[position] = values.mean() if len(values) else 0.0
    future = np.arange(len(y), len(y) + h)
    return intercept + slope * future + profile[future % m]


@dataclass(frozen=True)
class _Model:
    name: str
    fit: Callable[[np.ndarray, int, int], np.ndarray]
    min_points: Callable[[int], int]  # season length -> minimum training points


MODELS = [
    _Model("Naive", _naive, lambda m: 1),
    _Model("Moving average", _moving_average, lambda m: 4),
    _Model("Seasonal naive", _seasonal_naive, lambda m: m),
    _Model("Linear trend", _linear_trend, lambda m: 3),
    _Model("Damped Holt", _damped_holt, lambda m: 4),
    _Model("Trend + seasonality", _trend_seasonal, lambda m: m + 2),
]


# -- results ------------------------------------------------------------------------


@dataclass(frozen=True)
class ForecastResult:
    target: str  # "All baskets", or the item or category name
    granularity: Granularity
    horizon: int
    model: str  # model used for the forecast
    history: pd.DataFrame  # period, baskets
    forecast: pd.DataFrame  # period, forecast, lo80, hi80, lo95, hi95
    backtest: pd.DataFrame  # model, MAE, RMSE, MAPE %, accuracy %, chosen
    holdout: pd.DataFrame  # period, actual, and one column per model
    stats: dict[str, float] = field(default_factory=dict)


def _errors(actual: np.ndarray, predicted: np.ndarray) -> dict[str, float]:
    error = predicted - actual
    nonzero = actual != 0
    mape = (
        float(np.mean(np.abs(error[nonzero] / actual[nonzero])) * 100) if nonzero.any() else np.nan
    )
    total = np.abs(actual).sum()
    wape = float(np.abs(error).sum() / total * 100) if total else np.nan
    return {
        "MAE": float(np.mean(np.abs(error))),
        "RMSE": float(np.sqrt(np.mean(error**2))),
        "MAPE %": mape,
        "accuracy %": max(0.0, 100 - wape) if not np.isnan(wape) else np.nan,
        "bias": float(np.mean(error)),
    }


class ForecastService:
    def __init__(
        self, baskets: BasketRepository, queries: AnalyticsQueries, activity: ActivityLogger
    ) -> None:
        self.baskets = baskets
        self.queries = queries
        self.activity = activity
        self._lines: pd.DataFrame | None = None
        self._version: tuple[int, ...] | None = None
        self._lock = threading.Lock()

    # -- data -------------------------------------------------------------------------

    def _all_lines(self) -> pd.DataFrame:
        """Basket lines (date, item, category, basket), cached per data version."""
        version = self.baskets.data_version()
        with self._lock:
            if self._lines is None or version != self._version:
                frame = self.queries.all_lines(LineFilter(), pseudonymise=True).to_dataframe()
                frame = frame[["purchase_date", "item_name", "category_name", "transaction_id"]]
                frame = frame.assign(purchase_date=pd.to_datetime(frame["purchase_date"]))
                self._lines, self._version = frame, version
            return self._lines

    def items(self) -> list[str]:
        lines = self._all_lines()
        return (
            lines.groupby("item_name")["transaction_id"]
            .nunique()
            .sort_values(ascending=False)
            .index.tolist()
        )

    def categories(self) -> list[str]:
        lines = self._all_lines()
        counts = lines.dropna(subset=["category_name"]).groupby("category_name")
        return counts["transaction_id"].nunique().sort_values(ascending=False).index.tolist()

    def series(
        self, granularity: Granularity = "month", target: Target = "all", name: str | None = None
    ) -> pd.DataFrame:
        """Baskets per complete period: columns ``period`` (timestamp) and ``baskets``."""
        if granularity not in SEASON:
            raise ValidationError("Granularity must be week or month.")
        lines = self._all_lines()
        if lines.empty:
            return pd.DataFrame(columns=["period", "baskets"])
        first, last = lines["purchase_date"].min(), lines["purchase_date"].max()
        if target == "item":
            lines = lines[lines["item_name"] == name]
        elif target == "category":
            lines = lines[lines["category_name"] == name]
        elif target != "all":
            raise ValidationError("Target must be all, item or category.")
        if target != "all" and lines.empty:
            raise ValidationError(f"No baskets found for {name!r}.")

        freq = "W-SUN" if granularity == "week" else "M"
        periods = lines["purchase_date"].dt.to_period(freq)
        counts = lines.groupby(periods)["transaction_id"].nunique()
        full = pd.period_range(first.to_period(freq), last.to_period(freq), freq=freq)
        counts = counts.reindex(full, fill_value=0)
        # keep only periods the data covers completely (allow one missing day)
        complete = [
            p.start_time.normalize() >= first.normalize()
            and p.end_time.normalize() <= last.normalize() + pd.Timedelta(days=1)
            for p in counts.index
        ]
        counts = counts[complete]
        return pd.DataFrame(
            {"period": counts.index.to_timestamp(how="start"), "baskets": counts.to_numpy()}
        )

    # -- forecasting -------------------------------------------------------------------

    def forecast(
        self,
        granularity: Granularity = "month",
        horizon: int = 6,
        target: Target = "all",
        name: str | None = None,
        model: str = "auto",
    ) -> ForecastResult:
        if not isinstance(horizon, int) or not 1 <= horizon <= MAX_HORIZON.get(granularity, 0):
            raise ValidationError(
                f"Horizon must be 1 to {MAX_HORIZON.get(granularity, 12)} {granularity}s."
            )
        history = self.series(granularity, target, name)
        m = SEASON[granularity]
        y = history["baskets"].to_numpy(dtype=float)
        if len(y) < horizon + 4:
            raise ValidationError(
                f"Not enough history: {len(y)} complete {granularity}s for a {horizon}-step "
                "backtest. Shorten the horizon or use weekly data."
            )

        train, test = y[:-horizon], y[-horizon:]
        rows, holdout = [], {"period": history["period"].iloc[-horizon:].to_numpy(), "actual": test}
        for candidate in MODELS:
            if len(train) < candidate.min_points(m):
                continue
            predicted = np.maximum(candidate.fit(train, horizon, m), 0)
            holdout[candidate.name] = predicted
            rows.append({"model": candidate.name, **_errors(test, predicted)})
        backtest = pd.DataFrame(rows).sort_values(["MAE", "model"]).reset_index(drop=True)

        chosen = backtest["model"].iloc[0] if model == "auto" else model
        if chosen not in set(backtest["model"]):
            raise ValidationError(f"Model {model!r} is not available for this series.")
        backtest["chosen"] = backtest["model"] == chosen
        fit = next(c for c in MODELS if c.name == chosen).fit

        point = np.maximum(fit(y, horizon, m), 0)
        errors = holdout[chosen] - test
        sigma = float(np.sqrt(np.mean(errors**2))) or float(np.std(y)) * 0.1
        steps = np.arange(1, horizon + 1)
        spread = sigma * np.sqrt(steps / ((horizon + 1) / 2))  # averages to the backtest RMSE
        offset = pd.offsets.Week(1) if granularity == "week" else pd.offsets.MonthBegin(1)
        future = pd.date_range(history["period"].iloc[-1] + offset, periods=horizon, freq=offset)
        forecast = pd.DataFrame(
            {
                "period": future,
                "forecast": point,
                "lo80": np.maximum(point - Z80 * spread, 0),
                "hi80": point + Z80 * spread,
                "lo95": np.maximum(point - Z95 * spread, 0),
                "hi95": point + Z95 * spread,
            }
        )

        recent = y[-horizon:].sum()
        year_ago = y[-m - horizon : -m].sum() if len(y) >= m + horizon else np.nan
        stats = {
            "history_periods": float(len(y)),
            "last_period": float(y[-1]),
            "recent_total": float(recent),
            "forecast_total": float(point.sum()),
            "change_pct": float((point.sum() / recent - 1) * 100) if recent else np.nan,
            "yoy_pct": float((recent / year_ago - 1) * 100) if year_ago else np.nan,
            "mean": float(y.mean()),
            "volatility_pct": float(y.std() / y.mean() * 100) if y.mean() else np.nan,
            "peak_period": str(history.loc[history["baskets"].idxmax(), "period"].date()),
            "accuracy_pct": float(backtest.loc[backtest["chosen"], "accuracy %"].iloc[0]),
        }
        label = {"all": "All baskets"}.get(target, name or "")
        self.activity.record(
            "forecast", granularity=granularity, horizon=horizon, target=target, model=chosen
        )
        return ForecastResult(
            label,
            granularity,
            horizon,
            chosen,
            history,
            forecast,
            backtest,
            pd.DataFrame(holdout),
            stats,
        )

    def outlook(
        self,
        granularity: Granularity = "month",
        horizon: int = 3,
        by: Literal["item", "category"] = "item",
        top: int = 20,
    ) -> pd.DataFrame:
        """Forecast change for the most popular items or categories.

        ``change %`` compares the forecast total for the next ``horizon``
        periods with the actual total of the last ``horizon`` periods.
        """
        names = (self.items() if by == "item" else self.categories())[:top]
        rows = []
        for name in names:
            try:
                result = self.forecast(granularity, horizon, by, name)
            except ValidationError:
                continue
            change = result.stats["change_pct"]
            rows.append(
                {
                    by: name,
                    "recent baskets": int(result.stats["recent_total"]),
                    "forecast baskets": round(result.stats["forecast_total"], 1),
                    "change %": round(change, 1),
                    "year on year %": round(result.stats["yoy_pct"], 1),
                    "trend": "Rising" if change > 5 else "Falling" if change < -5 else "Stable",
                    "model": result.model,
                    "accuracy %": round(result.stats["accuracy_pct"], 1),
                }
            )
        frame = pd.DataFrame(rows)
        if not frame.empty:
            frame = frame.sort_values("change %", ascending=False).reset_index(drop=True)
        return frame
