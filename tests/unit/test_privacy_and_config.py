import logging
import os
import stat
import sys

import pytest

from basket_analytics.config import DEFAULT_CONFIG_PATH, AppConfig
from basket_analytics.exceptions import ConfigError
from basket_analytics.logging_setup import configure_logging, get_logger
from basket_analytics.privacy import KEY_ENV_VAR, Pseudonymiser, load_or_create_key, redact


def test_member_key_is_stable_and_keyed():
    first, second = Pseudonymiser(b"a" * 32), Pseudonymiser(b"b" * 32)
    assert first.member_key(1808) == first.member_key(1808)
    assert first.member_key(1808) != first.member_key(1809)
    assert first.member_key(1808) != second.member_key(1808)
    assert first.member_key(1808).startswith("M") and len(first.member_key(1808)) == 17
    assert "1808" not in first.member_key(1808)


def test_short_key_rejected_and_repr_hides_key():
    with pytest.raises(ValueError):
        Pseudonymiser(b"short")
    p = Pseudonymiser(b"secret-secret-secret")
    assert "secret" not in repr(p) and len(p.fingerprint) == 16


def test_key_file_is_created_once_with_owner_only_permissions(tmp_path, monkeypatch):
    monkeypatch.delenv(KEY_ENV_VAR, raising=False)
    path = tmp_path / "keys" / "pseudonym.key"
    key = load_or_create_key(path)
    assert load_or_create_key(path) == key and len(key) == 64
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_environment_variable_overrides_key_file(tmp_path, monkeypatch):
    monkeypatch.setenv(KEY_ENV_VAR, "from-environment-123456")
    assert load_or_create_key(tmp_path / "unused.key") == b"from-environment-123456"
    assert not (tmp_path / "unused.key").exists()


def test_too_short_key_file_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv(KEY_ENV_VAR, raising=False)
    path = tmp_path / "k.key"
    path.write_text("abc")
    with pytest.raises(ValueError):
        load_or_create_key(path)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("basket 1808_2015-07-21 deleted", "basket <basket> deleted"),
        ("member_number=1808 created", "member_number=<redacted> created"),
        ("Member 1808 erased", "Member <redacted> erased"),
        ("loaded /home/alice/data/file.csv", "loaded <path>/file.csv"),
        ("loaded C:\\Users\\alice\\file.csv", "loaded <path>/file.csv"),
        ("basket 42 has 3 lines", "basket 42 has 3 lines"),
    ],
)
def test_redact(message, expected):
    assert redact(message) == expected


def test_log_file_never_contains_member_numbers(tmp_path):
    config = AppConfig.load(DEFAULT_CONFIG_PATH, base_dir=tmp_path)
    configure_logging(config)
    get_logger("test").info("member %s basket %s", 1808, "1808_2015-07-21")
    for handler in logging.getLogger("basket_analytics").handlers:
        handler.flush()
    text = config.log_file.read_text(encoding="utf-8")
    assert "1808" not in text and "<redacted>" in text


def test_default_settings_load_and_resolve_paths(tmp_path):
    config = AppConfig.load(DEFAULT_CONFIG_PATH, base_dir=tmp_path)
    assert config.database == tmp_path / "data" / "processed" / "basket.db"
    assert config.min_group_size == 5 and config.default_limit <= config.max_limit


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"paths": {}}, "raw_csv"),
        (
            {
                "paths": {
                    "raw_csv": "a",
                    "database": "b",
                    "cleaned_csv": "c",
                    "pseudonym_key": "k",
                    "log_file": "l",
                },
                "queries": {"max_limit": 0},
            },
            "max_limit",
        ),
        (
            {
                "paths": {
                    "raw_csv": "a",
                    "database": "b",
                    "cleaned_csv": "c",
                    "pseudonym_key": "k",
                    "log_file": "l",
                },
                "logging": {"level": "LOUD"},
            },
            "level",
        ),
        (
            {
                "paths": {
                    "raw_csv": "a",
                    "database": "b",
                    "cleaned_csv": "c",
                    "pseudonym_key": "k",
                    "log_file": "l",
                },
                "cleaning": {"min_purchase_date": "1/1/2000"},
            },
            "min_purchase_date",
        ),
        (
            {
                "paths": {
                    "raw_csv": "a",
                    "database": "b",
                    "cleaned_csv": "c",
                    "pseudonym_key": "k",
                    "log_file": "l",
                },
                "privacy": {"min_group_size": True},
            },
            "min_group_size",
        ),
    ],
)
def test_invalid_settings(tmp_path, data, message):
    with pytest.raises(ConfigError, match=message):
        AppConfig.from_mapping(data, tmp_path)


def test_missing_and_malformed_config_files(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        AppConfig.load(tmp_path / "missing.toml")
    bad = tmp_path / "bad.toml"
    bad.write_text("[paths\n")
    with pytest.raises(ConfigError, match="not valid TOML"):
        AppConfig.load(bad)
