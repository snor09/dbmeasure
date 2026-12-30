from __future__ import annotations

import logging

import numpy as np
import pytest

from dbmeasure.capture import run_capture
from dbmeasure.classify import Classifier, italian_labels, load_labels
from dbmeasure.config import ConfigError, load_config
from dbmeasure.detect import SoundDetector
from dbmeasure.sounds import OTHER, load_sounds, parse_sound

QUIET, LOUD = 35.0, 70.0
SILENCE = ([QUIET] * 10, {})
DOG = {"Dog": 0.7}
GUITAR = {"Guitar": 0.3, "Music": 0.9}


def run(blocks, sounds=None, **options):
    """Fa scorrere (livelli, punteggi) al secondo; restituisce eventi e fasi."""
    config = load_config(None, overrides={"detection": options}).detection
    detector = SoundDetector(config, load_sounds() if sounds is None else sounds)
    events, phases = {}, []
    labels = load_labels()

    def note(updates):
        for update in updates:
            events[(update.event.category, update.event.start_ts)] = update.event
            phases.append((update.event.category, update.phase))

    for i, (levels, heard) in enumerate(blocks):
        scores = np.zeros(len(labels))
        for label, value in heard.items():
            scores[labels.index(label)] = value
        note(detector.process(1000 + i, levels, lambda: scores))
    note(detector.close())
    return list(events.values()), phases


def loud(seconds, heard, level=LOUD):
    return [([level] * 10, heard)] * seconds


def barking(seconds):
    return [([LOUD] * 3 + [QUIET] * 2 + [LOUD] * 3 + [QUIET] * 2, DOG)] * seconds


def test_barks_are_counted_in_one_event():
    (event,), phases = run([SILENCE] * 20 + barking(3) + [SILENCE] * 40)
    assert (event.category, event.count) == ("Cane", 6)
    assert (event.start_ts, event.end_ts) == (1020, 1023)
    assert (event.max_a, event.background_a) == (LOUD, QUIET)
    assert phases == [("Cane", "start"), ("Cane", "end")]


def test_long_pause_separates_events():
    blocks = [SILENCE] * 20 + barking(2) + [SILENCE] * 40 + barking(3) + [SILENCE] * 5
    events, _ = run(blocks)
    assert [e.count for e in events] == [4, 6]


def test_echo_does_not_merge_barks():
    blocks = [SILENCE] * 20 + [([80, 80, 70, 62, 56] * 2, DOG)] * 10 + [SILENCE] * 5
    assert run(blocks)[0][0].count == 20


def test_long_guitar_session_is_one_event_and_hides_music():
    (event,), phases = run([SILENCE] * 20 + loud(1800, GUITAR) + [SILENCE] * 70)
    assert event.category == "Chitarra"
    assert (event.start_ts, event.end_ts) == (1020, 2820)
    assert phases[-1] == ("Chitarra", "end")
    # Si salva di tanto in tanto, non a ogni secondo.
    assert len(phases) < 1800 / 4


def test_song_is_music_not_guitar():
    (event,), _ = run([SILENCE] * 20 + loud(30, {"Music": 0.9, "Guitar": 0.02}))
    assert event.category == "Musica"


def test_two_sounds_together():
    heard = {**GUITAR, **DOG}
    events, _ = run([SILENCE] * 20 + loud(20, heard))
    assert {e.category for e in events} == {"Chitarra", "Cane"}


def test_quiet_sounds_are_ignored():
    assert run([SILENCE] * 20 + loud(20, DOG, QUIET + 3)) == ([], [])
    assert run([SILENCE] * 20 + loud(20, DOG), min_level_dba=80) == ([], [])


def test_unknown_loud_sound_is_other():
    (event,), _ = run([SILENCE] * 20 + loud(4, {"Applause": 0.8}))
    assert (event.category, event.detail) == (OTHER, "Applause")
    assert run([SILENCE] * 20 + loud(4, {"Applause": 0.8}), other=False) == ([], [])


def test_new_module_is_enough_to_recognise_a_new_sound(tmp_path):
    (tmp_path / "gatto.yaml").write_text(
        'name: Gatto\nicon: "🐈"\nlabels: [Cat, Meow]\nmin_score: 0.2\n', encoding="utf-8"
    )
    sounds = load_sounds(tmp_path)
    (event,), _ = run([SILENCE] * 20 + loud(4, {"Meow": 0.6}), sounds)
    assert event.category == "Gatto"


def test_wrong_module_is_skipped_and_reported(tmp_path, caplog):
    good = 'name: {}\nicon: "x"\nlabels: [Cat]\nmin_score: 0.2\n'
    (tmp_path / "a.yaml").write_text(good.format("Gatto"), encoding="utf-8")
    (tmp_path / "b.yaml").write_text(good.format("Gatto"), encoding="utf-8")
    (tmp_path / "c.yaml").write_text("name: [", encoding="utf-8")
    (tmp_path / "d.yaml").write_text(good.format("Spento") + "enabled: false", encoding="utf-8")
    with caplog.at_level(logging.ERROR):
        assert [s.name for s in load_sounds(tmp_path)] == ["Gatto"]
    assert "b.yaml" in caplog.text and "c.yaml" in caplog.text


@pytest.mark.parametrize(
    "change",
    [{"labels": ["Inesistente"]}, {"labels": []}, {"min_score": 2}, {"min_score": None},
     {"gap_seconds": 0}, {"icon": ""}, {"name": OTHER}, {"sconosciuta": 1}, {"enabled": "no"}],
)
def test_invalid_module(change):
    good = {"name": "Gatto", "icon": "x", "labels": ["Cat"], "min_score": 0.2}
    parse_sound(good)
    with pytest.raises(ValueError):
        parse_sound({**good, **change})


def test_included_modules_are_all_valid(caplog):
    names = {sound.name for sound in load_sounds()}
    assert {"Cane", "Chitarra"} <= names
    assert not caplog.records
    assert {s.hidden_by for s in load_sounds()} - {None} <= names


@pytest.mark.parametrize("options", [{"loud_db": 0}, {"enabled": "si"}, {"other": 1}])
def test_invalid_detection_config(options):
    with pytest.raises(ConfigError):
        load_config(None, overrides={"detection": options})


@pytest.mark.parametrize("rate", [44100, 48000])
def test_real_model_recognises_a_tone(rate):
    classifier = Classifier(rate)
    t = np.arange(rate) / rate
    for _ in range(2):  # volume da microfono economico, con offset continuo
        classifier.feed(0.01 * np.sin(2 * np.pi * 1000 * t) + 0.02)
    best = load_labels()[int(np.argmax(classifier.scores()))]
    assert best in {"Sine wave", "Beep, bleep", "Dial tone", "Tuning fork", "Hum", "Music"}, best


class KnockingSource:
    """Audio sintetico: fruscio e, dal decimo secondo, 4 secondi di suono."""

    sample_rate = 44100
    paced = True

    def __init__(self):
        self.second = 0
        self.closed = False
        self.rng = np.random.default_rng(1)

    def read_block(self):
        n = self.sample_rate
        block = 0.0005 * self.rng.standard_normal(n) + 0.02
        if 10 <= self.second < 14:
            block += 0.3 * np.sin(2 * np.pi * 600 * np.arange(n) / n)
        self.second += 1
        return block.astype(np.float32)

    def close(self):
        self.closed = True


def test_capture_from_audio_to_event(config, store, caplog):
    source = KnockingSource()
    start, _ = store.day_bounds("2026-12-01")
    base = start + 8 * 3600
    with caplog.at_level(logging.INFO):
        run_capture(config, source, store, max_blocks=20, clock=lambda: base + source.second)
    assert source.closed
    events = store.events_day("2026-12-01")["events"]
    assert events and events[0]["start_ts"] in range(base + 10, base + 14)
    assert "inizio" in caplog.text and "fine, durata" in caplog.text


def test_capture_continues_without_classifier(config, store, monkeypatch, caplog):
    def broken(_rate):
        raise ImportError("manca")

    monkeypatch.setattr("dbmeasure.capture.Classifier", broken)
    assert run_capture(config, KnockingSource(), store, max_blocks=2) == 2
    assert "registro solo i livelli" in caplog.text


def test_every_label_has_one_italian_name():
    italian = italian_labels()
    assert len(set(italian.values())) == len(italian) == 521
    assert (italian["Bark"], italian["Rain"], italian["Field recording"]) == (
        "Abbaio", "Pioggia", "Registrazione sul campo",
    )
    # Un nome italiano non deve indicare un'altra etichetta inglese.
    assert all(italian.get(name, name) == name for name in italian.values())


def test_module_accepts_italian_labels():
    sound = parse_sound({"name": "x", "icon": "x", "labels": ["Pioggia", "Cat"], "min_score": 0.2})
    assert sound.labels == ("Rain", "Cat")
