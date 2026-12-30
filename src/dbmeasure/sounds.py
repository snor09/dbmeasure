"""Moduli dei suoni: un file YAML in `sounds/` per ogni rumore da riconoscere."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .classify import italian_labels, load_labels

log = logging.getLogger(__name__)

SOUNDS_DIR = Path(__file__).parent / "sounds"
OTHER = "Altro"
OTHER_ICON = "volume-2"


@dataclass(frozen=True)
class Sound:
    name: str
    icon: str
    labels: tuple[str, ...]
    min_score: float
    average_seconds: int = 1
    min_seconds: int = 1
    gap_seconds: int = 30
    count_as: str | None = None
    hidden_by: str | None = None
    enabled: bool = True
    # Testi per la dashboard in inglese.
    name_en: str | None = None
    count_as_en: str | None = None


def _number(data: dict[str, Any], key: str, low: float, high: float, kind: type) -> None:
    value = data.get(key, low)
    allowed = (int, float) if kind is float else (int,)
    if isinstance(value, bool) or not isinstance(value, allowed) or not low <= value <= high:
        raise ValueError(f"{key} deve essere un numero tra {low} e {high}")


def parse_sound(data: Any) -> Sound:
    if not isinstance(data, dict):
        raise ValueError("il file deve contenere name, icon, labels e min_score")
    unknown = set(data) - set(Sound.__dataclass_fields__)
    if unknown:
        raise ValueError(f"chiavi sconosciute: {', '.join(sorted(map(str, unknown)))}")
    for key in ("name", "icon"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"manca {key}")
    if data["name"] == OTHER:
        raise ValueError(f"il nome {OTHER!r} e' riservato")
    labels = data.get("labels")
    if not isinstance(labels, list) or not labels:
        raise ValueError("labels deve essere una lista di etichette")
    # Il modello usa etichette inglesi; nei file valgono anche quelle italiane.
    english = {italian: label for label, italian in italian_labels().items()}
    labels = [
        label if label in load_labels() else english.get(label, label) for label in labels
    ]
    for label in labels:
        if label not in load_labels():
            raise ValueError(
                f"etichetta sconosciuta {label!r}: cercarla con 'python -m dbmeasure sounds PAROLA'"
            )
    if "min_score" not in data:
        raise ValueError("manca min_score")
    _number(data, "min_score", 0.01, 1, float)
    _number(data, "average_seconds", 1, 60, int)
    _number(data, "min_seconds", 1, 600, int)
    _number(data, "gap_seconds", 1, 3600, int)
    for key in ("count_as", "hidden_by", "name_en", "count_as_en"):
        if data.get(key) is not None and not isinstance(data[key], str):
            raise ValueError(f"{key} deve essere un testo")
    if not isinstance(data.get("enabled", True), bool):
        raise ValueError("enabled deve essere true o false")
    return Sound(**{**data, "labels": tuple(labels)})


def load_sounds(directory: Path = SOUNDS_DIR) -> tuple[Sound, ...]:
    """Carica i moduli attivi. Uno sbagliato si salta, segnalandolo nel log:
    un errore di battitura non deve fermare la registrazione."""
    sounds: dict[str, Sound] = {}
    for path in sorted([*directory.glob("*.yaml"), *directory.glob("*.yml")]):
        try:
            sound = parse_sound(yaml.safe_load(path.read_text(encoding="utf-8")))
            if sound.name in sounds:
                raise ValueError(f"nome {sound.name!r} gia' usato da un altro modulo")
        except (OSError, ValueError, yaml.YAMLError) as exc:
            log.error("modulo %s ignorato: %s", path.name, exc)
            continue
        if sound.enabled:
            sounds[sound.name] = sound
    return tuple(sounds.values())
