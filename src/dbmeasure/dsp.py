"""Calcolo del livello sonoro pesato A (IEC 61672).

La pesatura e' un filtro IIR continuo ricavato dai poli analogici della
norma; `a_weight_curve` e' la curva teorica, usata come riferimento.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy.signal import bilinear_zpk, freqz_zpk, sosfilt, sosfilt_zi, zpk2sos

MIN_DBFS = -120.0
DB_AT_REFERENCE = 94.0


@dataclass(frozen=True)
class SampleMetrics:
    """Metriche di un blocco di un secondo, espresse in dBA."""

    leq_a: float
    min_a: float
    max_a: float
    dbfs: float
    leq_dbfs: float
    levels: tuple[float, ...] = ()  # dBA delle sottofinestre da 100 ms


def _to_db(power: float) -> float:
    if not np.isfinite(power) or power <= 0.0:
        return MIN_DBFS
    return max(10.0 * math.log10(power), MIN_DBFS)


def a_weight_curve(frequencies: np.ndarray) -> np.ndarray:
    """Risposta A-weighting (IEC 61672) per le frequenze date in Hz.

    Il termine +2 dB e' quello che porta il valore a 0 dB a 1 kHz.
    """
    f = np.asarray(frequencies, dtype=np.float64)
    f2 = f * f
    numerator = (12194.0**2) * f2 * f2
    denominator = (
        (f2 + 20.6**2)
        * np.sqrt((f2 + 107.7**2) * (f2 + 737.9**2))
        * (f2 + 12194.0**2)
    )
    weights = np.zeros_like(f)
    np.divide(numerator, denominator, out=weights, where=denominator > 0)
    return weights * (10.0 ** (2.0 / 20.0))


class AWeighting:
    """Filtro A continuo nel tempo: conserva lo stato tra un blocco e l'altro.

    Filtrare in modo continuo, invece di analizzare spezzoni da 100 ms con
    una FFT, evita che le basse frequenze si spargano su quelle udibili e
    gonfino il livello.
    """

    def __init__(self, sample_rate: int) -> None:
        self.sample_rate = sample_rate
        self._sos = _a_weight_sos(sample_rate)
        self._state: np.ndarray | None = None

    def process(self, block: np.ndarray) -> np.ndarray:
        samples = np.asarray(block, dtype=np.float64)
        if samples.size == 0:
            return samples
        if self._state is None:
            # Parte a regime sul primo campione: una componente continua del
            # microfono non deve sembrare un colpo all'avvio.
            self._state = sosfilt_zi(self._sos) * samples[0]
        filtered, self._state = sosfilt(self._sos, samples, zi=self._state)
        return filtered


@lru_cache(maxsize=8)
def _a_weight_sos(sample_rate: int) -> np.ndarray:
    """Filtro digitale A-weighting (bilineare), 0 dB a 1 kHz."""
    poles = -2.0 * np.pi * np.array(
        [20.598997, 20.598997, 107.65265, 737.86223, 12194.217, 12194.217]
    )
    z, p, k = bilinear_zpk(np.zeros(4), poles, 1.0, sample_rate)
    _, response = freqz_zpk(z, p, k, worN=[1000.0], fs=sample_rate)
    return zpk2sos(z, p, k / abs(response[0]))


def weighted_dbfs(block: np.ndarray, sample_rate: int) -> float:
    """Livello RMS pesato A di un blocco isolato, in dBFS RMS."""
    return rms_dbfs(AWeighting(sample_rate).process(block))


def rms_dbfs(block: np.ndarray) -> float:
    """Livello RMS non pesato di un blocco, in dBFS."""
    samples = np.asarray(block, dtype=np.float64)
    if samples.size == 0:
        return MIN_DBFS
    return _to_db(float(np.mean(samples**2)))


def _energy_average(levels: list[float]) -> float:
    """Media energetica (Leq) di una lista di livelli in dB."""
    if not levels:
        return MIN_DBFS
    linear = np.mean(np.power(10.0, np.asarray(levels, dtype=np.float64) / 10.0))
    return _to_db(float(linear))


def analyze_block(
    block: np.ndarray,
    sample_rate: int,
    reference_dbfs: float,
    offset_db: float = 0.0,
    sub_blocks: int = 10,
    weighting: AWeighting | None = None,
) -> SampleMetrics:
    """Analizza un blocco di un secondo e restituisce le metriche in dBA.

    min_a e max_a sono calcolati su sottofinestre da 100 ms; leq_a e'
    la media energetica delle stesse sottofinestre. Per un flusso continuo
    passare sempre lo stesso `weighting`.
    """
    samples = np.asarray(block, dtype=np.float64)
    if samples.size == 0:
        raise ValueError("blocco audio vuoto")

    if weighting is None:
        weighting = AWeighting(sample_rate)
    parts = np.array_split(weighting.process(samples), max(1, sub_blocks))
    sub_levels = [rms_dbfs(part) for part in parts]
    leq_dbfs = _energy_average(sub_levels)

    to_dba = lambda level: DB_AT_REFERENCE + (level - reference_dbfs) + offset_db
    return SampleMetrics(
        leq_a=to_dba(leq_dbfs),
        min_a=to_dba(min(sub_levels)),
        max_a=to_dba(max(sub_levels)),
        dbfs=rms_dbfs(samples),
        leq_dbfs=leq_dbfs,
        levels=tuple(to_dba(level) for level in sub_levels),
    )
