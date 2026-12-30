"""Riconoscimento dei suoni con la rete YAMNet (521 etichette AudioSet)."""

from __future__ import annotations

import csv
from functools import lru_cache
from math import gcd
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

MODEL_DIR = Path(__file__).parent / "models"
MODEL_RATE = 16000
WINDOW = 15600  # campioni richiesti dal modello (0,975 s)
HOP = 8000
# Un microfono economico registra piano: il volume si normalizza prima
# dell'analisi, entro un limite per non amplificare il solo fruscio.
TARGET_RMS = 0.1
MAX_GAIN = 300.0


@lru_cache(maxsize=1)
def load_labels() -> tuple[str, ...]:
    with (MODEL_DIR / "labels.csv").open(encoding="utf-8", newline="") as handle:
        return tuple(row["display_name"] for row in csv.DictReader(handle))


@lru_cache(maxsize=1)
def italian_labels() -> dict[str, str]:
    """Traduzione delle etichette: inglese -> italiano."""
    lines = (MODEL_DIR / "labels_it.txt").read_text(encoding="utf-8").splitlines()
    return dict(zip(load_labels(), lines, strict=True))


class Classifier:
    """Punteggi 0-1 di ogni etichetta per ogni blocco audio di un secondo."""

    def __init__(self, sample_rate: int) -> None:
        # Import ritardato: serve solo a chi acquisisce, non al webserver.
        from ai_edge_litert.interpreter import Interpreter

        divisor = gcd(sample_rate, MODEL_RATE)
        self._up = MODEL_RATE // divisor
        self._down = sample_rate // divisor
        self._buffer = np.zeros(WINDOW + HOP, dtype=np.float64)
        self._model = Interpreter(str(MODEL_DIR / "yamnet.tflite"), num_threads=1)
        self._model.allocate_tensors()
        self._input = self._model.get_input_details()[0]["index"]
        self._output = self._model.get_output_details()[0]["index"]

    def feed(self, block: np.ndarray) -> None:
        """Aggiunge un blocco; va chiamato sempre, anche se poi non si analizza."""
        samples = np.asarray(block, dtype=np.float64)
        # Senza la componente continua, che alcuni microfoni hanno.
        samples = resample_poly(samples - samples.mean(), self._up, self._down)
        self._buffer = np.concatenate([self._buffer, samples])[-(WINDOW + HOP) :]

    def scores(self) -> np.ndarray:
        """Massimo su due finestre sovrapposte: un suono breve non cade a cavallo."""
        return np.maximum(self._run(self._buffer[:WINDOW]), self._run(self._buffer[HOP:]))

    def _run(self, window: np.ndarray) -> np.ndarray:
        rms = float(np.sqrt(np.mean(window**2)))
        gain = min(TARGET_RMS / max(rms, 1e-9), MAX_GAIN)
        self._model.set_tensor(self._input, np.clip(window * gain, -1, 1).astype(np.float32))
        self._model.invoke()
        return self._model.get_tensor(self._output)[0].copy()
