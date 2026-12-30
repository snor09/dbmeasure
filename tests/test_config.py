from __future__ import annotations

import pytest

from dbmeasure.config import ConfigError, load_config


def test_defaults_are_loaded():
    config = load_config(None)
    assert config.retention.raw_days == 15
    assert config.retention.bucket_months == 12
    assert config.calibration.reference_dbfs_at_94db == -26.0
    assert config.block_samples == 48000


def test_environment_override(monkeypatch):
    monkeypatch.setenv("DBMEASURE_RETENTION_BUCKET_MONTHS", "6")
    config = load_config(None)
    assert config.retention.bucket_months == 6


def test_explicit_override_wins(monkeypatch):
    monkeypatch.setenv("DBMEASURE_RETENTION_BUCKET_MONTHS", "6")
    config = load_config(None, overrides={"retention": {"bucket_months": 3}})
    assert config.retention.bucket_months == 3


@pytest.mark.parametrize("value", [0, -1, 121, "abc"])
def test_invalid_months_are_rejected(value):
    with pytest.raises(ConfigError):
        load_config(None, overrides={"retention": {"bucket_months": value}})


def test_archive_cannot_be_shorter_than_raw():
    with pytest.raises(ConfigError):
        load_config(
            None,
            overrides={"retention": {"raw_days": 60, "bucket_months": 1}},
        )


def test_invalid_purge_time():
    with pytest.raises(ConfigError):
        load_config(None, overrides={"retention": {"purge_time": "25:99"}})


def test_unknown_file_key_is_rejected(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("retention:\n  sbagliato: 3\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)
