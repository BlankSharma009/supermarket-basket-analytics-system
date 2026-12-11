"""Forecasting models and error measures on synthetic series."""

from __future__ import annotations

import numpy as np
import pytest

from basket_analytics.services import forecasting as fc


def test_linear_trend_extends_a_straight_line():
    y = np.array([10.0, 12, 14, 16, 18])
    assert fc._linear_trend(y, 3, 12) == pytest.approx([20, 22, 24])


def test_seasonal_naive_repeats_last_season():
    y = np.array([1.0, 2, 3, 4, 5, 6])
    assert list(fc._seasonal_naive(y, 4, 3)) == [4, 5, 6, 4]


def test_moving_average_uses_recent_window():
    assert fc._moving_average(np.array([0.0, 0, 3, 6, 9]), 2, 12) == pytest.approx([6, 6])
    assert fc._moving_average(np.array([0.0, 4, 4, 4, 4]), 1, 52) == pytest.approx([4])


def test_damped_holt_is_flat_on_a_constant_series():
    assert fc._damped_holt(np.full(20, 50.0), 4, 12) == pytest.approx([50] * 4)


def test_trend_seasonal_recovers_a_seasonal_pattern():
    season = np.array([10.0, -10, 0, 5])
    y = np.array([100 + 2 * t + season[t % 4] for t in range(16)])
    expected = [100 + 2 * t + season[t % 4] for t in range(16, 20)]
    assert fc._trend_seasonal(y, 4, 4) == pytest.approx(expected, abs=1.5)


def test_errors_report_mae_rmse_mape_and_accuracy():
    e = fc._errors(np.array([100.0, 200]), np.array([110.0, 180]))
    assert e["MAE"] == pytest.approx(15)
    assert e["RMSE"] == pytest.approx(np.sqrt((100 + 400) / 2))
    assert e["MAPE %"] == pytest.approx(10)
    assert e["accuracy %"] == pytest.approx(100 - 30 / 300 * 100)
    assert e["bias"] == pytest.approx(-5)


def test_every_model_has_a_description():
    assert {m.name for m in fc.MODELS} == set(fc.MODEL_NOTES)
