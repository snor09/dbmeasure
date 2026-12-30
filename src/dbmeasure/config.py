"""Caricamento e validazione della configurazione.

Il file di configurazione e' l'unica sorgente di verita'; le variabili
d'ambiente e gli override espliciti servono solo per simulazioni one-off.
Precedenza: override espliciti > variabili d'ambiente > file > default.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml


class ConfigError(ValueError):
    """Configurazione non valida o non leggibile."""


DEFAULTS: dict[str, Any] = {
    "audio": {
        "device": "auto",
        "channel": 0,
        "sample_rate": 48000,
        "block_seconds": 1,
    },
    "calibration": {
        "reference_dbfs_at_94db": -26.0,
        "offset_db": 0.0,
    },
    "detection": {
        "enabled": True,
        "gate_db": 6.0,
        "loud_db": 15.0,
        "min_level_dba": 0.0,
        "max_pulse_seconds": 3.0,
        "other": True,
    },
    "storage": {
        "db_path": "measurements.db",
        "auto_vacuum": "incremental",
    },
    "retention": {
        "raw_days": 15,
        "bucket_minutes": 10,
        "bucket_months": 12,
        "purge_time": "03:30",
    },
    "timezone": "Europe/Rome",
    "web": {
        "host": "127.0.0.1",
        "port": 8000,
    },
    "simulation": {
        "level_dbfs": -50.0,
        "tone_hz": 1000.0,
    },
}

_ENV_OVERRIDES: dict[str, tuple[str, ...]] = {
    "DBMEASURE_AUDIO_DEVICE": ("audio", "device"),
    "DBMEASURE_AUDIO_CHANNEL": ("audio", "channel"),
    "DBMEASURE_RETENTION_RAW_DAYS": ("retention", "raw_days"),
    "DBMEASURE_RETENTION_BUCKET_MINUTES": ("retention", "bucket_minutes"),
    "DBMEASURE_RETENTION_BUCKET_MONTHS": ("retention", "bucket_months"),
    "DBMEASURE_STORAGE_DB_PATH": ("storage", "db_path"),
    "DBMEASURE_WEB_HOST": ("web", "host"),
    "DBMEASURE_WEB_PORT": ("web", "port"),
}


@dataclass(frozen=True)
class AudioConfig:
    device: str | int | None
    channel: int
    sample_rate: int
    block_seconds: int


@dataclass(frozen=True)
class CalibrationConfig:
    reference_dbfs_at_94db: float
    offset_db: float


@dataclass(frozen=True)
class DetectionConfig:
    enabled: bool
    gate_db: float
    loud_db: float
    min_level_dba: float
    max_pulse_seconds: float
    other: bool


@dataclass(frozen=True)
class StorageConfig:
    db_path: str
    auto_vacuum: str


@dataclass(frozen=True)
class RetentionConfig:
    raw_days: int
    bucket_minutes: int
    bucket_months: int
    purge_time: str


@dataclass(frozen=True)
class WebConfig:
    host: str
    port: int


@dataclass(frozen=True)
class SimulationConfig:
    level_dbfs: float
    tone_hz: float


@dataclass(frozen=True)
class Config:
    audio: AudioConfig
    calibration: CalibrationConfig
    detection: DetectionConfig
    storage: StorageConfig
    retention: RetentionConfig
    timezone: str
    web: WebConfig
    simulation: SimulationConfig

    @property
    def block_samples(self) -> int:
        return self.audio.sample_rate * self.audio.block_seconds

    def as_dict(self) -> dict[str, Any]:
        return {
            "audio": vars(self.audio),
            "calibration": vars(self.calibration),
            "detection": vars(self.detection),
            "storage": vars(self.storage),
            "retention": vars(self.retention),
            "timezone": self.timezone,
            "web": vars(self.web),
            "simulation": vars(self.simulation),
        }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key not in result:
            raise ConfigError(f"chiave sconosciuta nella configurazione: {key!r}")
        if isinstance(value, dict):
            if not isinstance(result[key], dict):
                raise ConfigError(f"{key!r} deve essere una sezione, non un valore")
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _set_path(data: dict[str, Any], parts: tuple[str, ...], value: Any) -> None:
    current: Any = data
    for part in parts[:-1]:
        current = current[part]
    current[parts[-1]] = value


def _cast_like(current: Any, raw: str) -> Any:
    if isinstance(current, bool):
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(current, int):
        return int(raw)
    if isinstance(current, float):
        return float(raw)
    if current is None:
        return raw
    return type(current)(raw)


def _validate(data: dict[str, Any]) -> None:
    audio = data["audio"]
    device = audio["device"]
    if device is not None and (
        isinstance(device, bool) or not isinstance(device, (str, int)) or not str(device).strip()
    ):
        raise ConfigError("audio.device deve essere \"auto\", un nome o un indice")
    if not isinstance(audio["sample_rate"], int) or audio["sample_rate"] < 8000:
        raise ConfigError("audio.sample_rate deve essere un intero >= 8000")
    if not isinstance(audio["block_seconds"], int) or audio["block_seconds"] != 1:
        raise ConfigError("audio.block_seconds deve essere 1")
    if not isinstance(audio["channel"], int) or audio["channel"] not in (0, 1):
        raise ConfigError("audio.channel deve essere 0 o 1")

    cal = data["calibration"]
    ref = cal["reference_dbfs_at_94db"]
    if not isinstance(ref, (int, float)) or ref >= 0:
        raise ConfigError("calibration.reference_dbfs_at_94db deve essere negativo")
    if not isinstance(cal["offset_db"], (int, float)):
        raise ConfigError("calibration.offset_db deve essere numerico")

    det = data["detection"]
    for key in ("enabled", "other"):
        if not isinstance(det[key], bool):
            raise ConfigError(f"detection.{key} deve essere true o false")
    for key, low, high in (
        ("gate_db", 1, 60),
        ("loud_db", 3, 60),
        ("min_level_dba", 0, 130),
        ("max_pulse_seconds", 0.2, 30),
    ):
        value = det[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ConfigError(f"detection.{key} deve essere tra {low} e {high}")

    storage = data["storage"]
    if not isinstance(storage["db_path"], str) or not storage["db_path"].strip():
        raise ConfigError("storage.db_path non puo' essere vuoto")
    if storage["auto_vacuum"] not in ("incremental", "full", "none"):
        raise ConfigError("storage.auto_vacuum deve essere incremental, full o none")

    ret = data["retention"]
    raw_days = ret["raw_days"]
    months = ret["bucket_months"]
    minutes = ret["bucket_minutes"]
    if not isinstance(raw_days, int) or not 1 <= raw_days <= 365:
        raise ConfigError("retention.raw_days deve essere tra 1 e 365")
    if not isinstance(months, int) or not 1 <= months <= 120:
        raise ConfigError("retention.bucket_months deve essere tra 1 e 120")
    if minutes not in (1, 2, 5, 10, 15, 30, 60) or 1440 % minutes != 0:
        raise ConfigError("retention.bucket_minutes deve dividere esattamente 1440")
    if months * 30 < raw_days:
        raise ConfigError("l'archivio (mesi) non puo' essere piu' corto del grezzo (giorni)")
    try:
        hour, minute = ret["purge_time"].split(":")
        if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
            raise ValueError
    except (ValueError, AttributeError):
        raise ConfigError("retention.purge_time deve essere nel formato HH:MM") from None

    try:
        ZoneInfo(data["timezone"])
    except (ZoneInfoNotFoundError, TypeError):
        raise ConfigError(f"timezone non valido: {data['timezone']!r}") from None

    web = data["web"]
    if not isinstance(web["port"], int) or not 1 <= web["port"] <= 65535:
        raise ConfigError("web.port deve essere tra 1 e 65535")

    sim = data["simulation"]
    if not isinstance(sim["level_dbfs"], (int, float)) or sim["level_dbfs"] > 0:
        raise ConfigError("simulation.level_dbfs deve essere <= 0")
    if not isinstance(sim["tone_hz"], (int, float)) or sim["tone_hz"] <= 0:
        raise ConfigError("simulation.tone_hz deve essere positivo")


def load_config(
    path: str | Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> Config:
    """Carica, unisce e valida la configurazione."""
    data = copy.deepcopy(DEFAULTS)

    if path is not None:
        config_path = Path(path)
        if not config_path.is_file():
            raise ConfigError(f"file di configurazione non trovato: {config_path}")
        with config_path.open("r", encoding="utf-8") as handle:
            loaded = yaml.safe_load(handle) or {}
        if not isinstance(loaded, dict):
            raise ConfigError("la configurazione deve essere una mappa YAML")
        data = _deep_merge(data, loaded)

    for env_name, keypath in _ENV_OVERRIDES.items():
        if env_name in os.environ:
            current = data
            for part in keypath:
                current = current[part]
            _set_path(data, keypath, _cast_like(current, os.environ[env_name]))

    if overrides:
        data = _deep_merge(data, overrides)

    _validate(data)

    return Config(
        audio=AudioConfig(**data["audio"]),
        calibration=CalibrationConfig(**data["calibration"]),
        detection=DetectionConfig(**data["detection"]),
        storage=StorageConfig(**data["storage"]),
        retention=RetentionConfig(**data["retention"]),
        timezone=data["timezone"],
        web=WebConfig(**data["web"]),
        simulation=SimulationConfig(**data["simulation"]),
    )
