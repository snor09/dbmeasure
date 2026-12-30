"""Dai livelli e dai punteggi del classificatore agli eventi sonori.

Un evento e' un periodo in cui si sente un certo rumore (cane, chitarra...).
Per iniziare, il suono deve superare il rumore di fondo recente di `gate_db`;
poi continua finche' il classificatore lo riconosce, cosi' una suonata lunga
non viene assorbita dal fondo. Un rumore forte che nessun modulo
riconosce diventa un evento "Altro".
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Iterable

import numpy as np

from .classify import load_labels
from .config import DetectionConfig
from .sounds import OTHER, Sound

WINDOW_SECONDS = 0.1
BACKGROUND_SECONDS = 60
WARMUP_SECONDS = 5
# Un evento in corso si salva solo ogni tanto, per non consumare la microSD.
SAVE_SECONDS = 5
# "Altro" si registra solo se nessun suono noto e' stato sentito di recente.
OTHER_HOLDOFF_SECONDS = 5
OTHER_MIN_SECONDS = 2
OTHER_GAP_SECONDS = 30
# Chi "copre" un altro suono (la chitarra copre la musica) lo fa anche
# nelle brevi incertezze del classificatore.
HIDE_SECONDS = 15
# Un colpo finisce quando il livello scende di tanto sotto la soglia: evita di
# contare due volte un abbaio che oscilla attorno alla soglia.
HYSTERESIS_DB = 5.0
# Con abbai forti e ravvicinati l'eco non fa tornare il livello al fondo: un
# abbaio finisce anche se cala di DROP_DB dal picco, e il successivo inizia
# quando il livello risale di RISE_DB.
DROP_DB = 10.0
RISE_DB = 6.0


@dataclass
class Event:
    category: str
    start_ts: int
    end_ts: int
    max_a: float
    background_a: float
    count: int | None = None  # colpi contati (abbai), se il modulo li conta
    detail: str = ""  # etichetta del classificatore piu' probabile


@dataclass
class Update:
    """Novita' da registrare: phase vale "start", "update" oppure "end"."""

    phase: str
    event: Event


class PulseCounter:
    """Conta i colpi brevi (per esempio gli abbai) nei livelli a 100 ms."""

    def __init__(self, max_seconds: float) -> None:
        self._max_run = round(max_seconds / WINDOW_SECONDS)
        self._run = 0
        self._run_max = 0.0
        self._valley = float("-inf")

    def process(self, levels: Iterable[float], threshold: float) -> int:
        """Restituisce i colpi terminati in questo blocco."""
        pulses = 0
        for level in levels:
            if self._run:
                if level >= max(threshold - HYSTERESIS_DB, self._run_max - DROP_DB):
                    self._run += 1
                    self._run_max = max(self._run_max, level)
                else:
                    if self._run <= self._max_run:
                        pulses += 1
                    self._run = 0
                    self._valley = level
            elif level >= threshold and level >= self._valley + RISE_DB:
                self._run = 1
                self._run_max = level
            elif level < threshold - HYSTERESIS_DB:
                self._valley = float("-inf")
            else:
                self._valley = min(self._valley, level)
        return pulses


@dataclass
class _Track:
    """Stato di un suono. I tempi sono in blocchi, non in ore di sistema:
    l'orologio puo' essere corretto da NTP durante la misura."""

    name: str
    min_score: float
    min_seconds: int
    gap: int
    columns: list[int] = field(default_factory=list)
    counts: bool = False
    hidden_by: str | None = None
    history: deque[float] = field(default_factory=lambda: deque(maxlen=1))
    event: Event | None = None
    confirmed: bool = False
    hits: int = 0
    last_hit: int = -(10**9)
    last_save: int = 0
    labels: dict[str, float] = field(default_factory=dict)


class SoundDetector:
    """Elabora un blocco al secondo e segue gli eventi di ogni modulo."""

    def __init__(self, config: DetectionConfig, sounds: Iterable[Sound]) -> None:
        self.config = config
        self._levels: deque[float] = deque(maxlen=round(BACKGROUND_SECONDS / WINDOW_SECONDS))
        self._warmup = round(WARMUP_SECONDS / WINDOW_SECONDS)
        self._pulses = PulseCounter(config.max_pulse_seconds)
        self._recent_pulses: deque[int] = deque([0, 0], maxlen=2)
        self._block = 0
        # Prima chi copre altri suoni, poi chi puo' essere coperto.
        self._tracks = [
            self._make_track(s) for s in sorted(sounds, key=lambda s: s.hidden_by is not None)
        ]
        self._by_name = {track.name: track for track in self._tracks}
        self._other = _Track(OTHER, 0, OTHER_MIN_SECONDS, OTHER_GAP_SECONDS)

    @staticmethod
    def _make_track(sound: Sound) -> _Track:
        labels = load_labels()
        return _Track(
            sound.name,
            sound.min_score,
            sound.min_seconds,
            sound.gap_seconds,
            [labels.index(label) for label in sound.labels],
            sound.count_as is not None,
            sound.hidden_by,
            deque(maxlen=sound.average_seconds),
        )

    def process(
        self,
        ts: int,
        levels: Iterable[float],
        classify: Callable[[], np.ndarray],
    ) -> list[Update]:
        """`classify` viene chiamata solo se c'e' qualcosa da riconoscere."""
        levels = list(levels)
        self._block += 1
        updates: list[Update] = []
        if len(self._levels) >= self._warmup:
            # Il 30-esimo percentile ignora i rumori brevi anche se frequenti.
            background = float(np.percentile(self._levels, 30))
            peak = max(levels)
            loud = max(background + self.config.loud_db, self.config.min_level_dba)
            self._recent_pulses.append(self._pulses.process(levels, loud))
            audible = peak >= max(background + self.config.gate_db, self.config.min_level_dba)
            following = any(t.event is not None for t in (*self._tracks, self._other))
            scores = classify() if audible or following else None

            for track in self._tracks:
                self._follow(track, scores, ts, peak, background, updates)
            if self.config.other:
                # Conta anche il sospetto di un modulo che sta ancora facendo la
                # media: altrimenti ogni suono inizierebbe come "Altro".
                recognised = any(
                    self._block - t.last_hit < OTHER_HOLDOFF_SECONDS
                    or t.history[-1] >= t.min_score / 2
                    for t in self._tracks
                )
                if scores is not None and peak >= loud and not recognised:
                    best = int(np.argmax(scores))
                    self._hit(self._other, ts, ts, peak, background, best, scores, updates)
            for track in (*self._tracks, self._other):
                self._expire(track, updates)
        self._levels.extend(levels)
        return updates

    def close(self) -> list[Update]:
        """Chiude gli eventi in corso, quando l'acquisizione si ferma."""
        updates: list[Update] = []
        self._block += 10**9
        for track in (*self._tracks, self._other):
            self._expire(track, updates)
        return updates

    def _follow(
        self,
        track: _Track,
        scores: np.ndarray | None,
        ts: int,
        peak: float,
        background: float,
        updates: list[Update],
    ) -> None:
        score, best = 0.0, 0
        if scores is not None:
            best = max(track.columns, key=lambda column: scores[column])
            score = float(scores[best])
        track.history.append(score)
        average = sum(track.history) / track.history.maxlen
        if average < track.min_score or score < track.min_score / 2:
            return
        hider = self._by_name.get(track.hidden_by or "")
        if hider and hider.confirmed and self._block - hider.last_hit < HIDE_SECONDS:
            return
        # La media si alza in ritardo: l'inizio e' dove il suono e' comparso.
        start = ts
        if track.event is None:
            for age, value in enumerate(reversed(track.history)):
                if value < track.min_score / 2:
                    break
                start = ts - age
        self._hit(track, ts, start, peak, background, best, scores, updates)

    def _hit(
        self,
        track: _Track,
        ts: int,
        start: int,
        peak: float,
        background: float,
        best: int,
        scores: np.ndarray,
        updates: list[Update],
    ) -> None:
        if track.event is None:
            count = 0 if track.counts else None
            track.event = Event(track.name, start, ts + 1, peak, background, count)
            track.hits = ts - start
            track.labels = {}
        event = track.event
        track.hits += 1
        # L'evento conta gli abbai del secondo prima, quando e' iniziato.
        fresh = self._recent_pulses[-1]
        if track.counts:
            contiguous = track.last_hit == self._block - 1
            event.count += fresh if contiguous else sum(self._recent_pulses)
        track.last_hit = self._block
        event.end_ts = max(event.end_ts, ts + 1)
        event.max_a = max(event.max_a, peak)
        label = load_labels()[best]
        track.labels[label] = track.labels.get(label, 0.0) + float(scores[best])
        event.detail = max(track.labels, key=track.labels.get)
        if not track.confirmed and track.hits >= track.min_seconds:
            track.confirmed = True
            track.last_save = self._block
            updates.append(Update("start", event))
        elif track.confirmed and self._block - track.last_save >= SAVE_SECONDS:
            track.last_save = self._block
            updates.append(Update("update", event))

    def _expire(self, track: _Track, updates: list[Update]) -> None:
        if track.event is None or self._block - track.last_hit <= track.gap:
            return
        if track.confirmed:
            updates.append(Update("end", track.event))
        track.event = None
        track.confirmed = False
