"""Composition root and the command-line import, end to end on a small CSV."""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import pytest

from basket_analytics.bootstrap import build_services
from basket_analytics.config import AppConfig
from basket_analytics.import_data import main
from basket_analytics.logging_setup import LOGGER_NAME

CSV = (
    "Member_number,Date,itemDescription\r\n"
    "1808,21-07-2015,tropical fruit\r\n"
    "1808,21-07-2015,whole milk\r\n"
    "2552,05-01-2015,whole milk\r\n"
    "2552,05-01-2015,yogurt\r\n"
    "2300,19-09-2015,pip fruit\r\n"
    "abc,19-09-2015,pip fruit\r\n"
)


@pytest.fixture(autouse=True)
def _detach_file_handlers():
    yield
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        if getattr(handler, "_basket_analytics", False):
            logger.removeHandler(handler)
            handler.close()


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    (tmp_path / "data.csv").write_text(CSV, encoding="utf-8", newline="")
    paths = {
        "raw_csv": "data.csv",
        "database": "basket.db",
        "cleaned_csv": "clean.csv",
        "pseudonym_key": "pseudonym.key",
        "log_file": "app.log",
        "output_dir": "out",
    }
    lines = ["[paths]"] + [f'{k} = "{(tmp_path / v).as_posix()}"' for k, v in paths.items()]
    path = tmp_path / "settings.toml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_build_services_wires_everything(config_file):
    app = build_services(AppConfig.load(config_file), today=date(2026, 12, 9))
    try:
        result = app.imports.run_import()
        assert result.report.line_count == 5 and result.report.rows_rejected == 1
        assert app.analytics.summary()["basket_count"] == 3
        assert [r.item_name for r in app.algorithms.recommend("whole milk")] == [
            "tropical fruit",
            "yogurt",
        ]
    finally:
        app.close()


def test_cli_import_with_all_outputs(config_file, tmp_path, capsys):
    code = main(["--config", str(config_file), "--export-cleaned", "--charts", "--report"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Import run 1" in out
    assert len(list((tmp_path / "out" / "charts").glob("*.png"))) == 7
    assert (tmp_path / "out" / "exports" / "basket_analytics_report.xlsx").exists()
    cleaned = (tmp_path / "clean.csv").read_text(encoding="utf-8")
    assert "1808" not in cleaned and "2552" not in cleaned  # pseudonymised
    log = (tmp_path / "app.log").read_text(encoding="utf-8")
    assert "import" in log and "1808" not in log


def test_cli_replace_mode_can_run_twice(config_file, capsys):
    assert main(["--config", str(config_file)]) == 0
    assert main(["--config", str(config_file), "--replace"]) == 0
    assert "Import run 2" in capsys.readouterr().out


def test_cli_missing_config_exits_2(tmp_path, capsys):
    assert main(["--config", str(tmp_path / "nope.toml")]) == 2
    assert "Configuration error" in capsys.readouterr().err


def test_cli_missing_csv_exits_1(config_file, tmp_path, capsys):
    (tmp_path / "data.csv").unlink()
    assert main(["--config", str(config_file)]) == 1
    assert "Import failed" in capsys.readouterr().err
