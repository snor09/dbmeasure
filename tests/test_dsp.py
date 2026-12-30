from __future__ import annotations

import numpy as np
import pytest

from dbmeasure.dsp import AWeighting, a_weight_curve, analyze_block, rms_dbfs, weighted_dbfs

SAMPLE_RATE = 48000
REFERENCE = -26.0


def sine(level_dbfs: float, hz: float, n: int = SAMPLE_RATE) -> np.ndarray:
    amplitude = np.sqrt(2.0) * 10.0 ** (level_dbfs / 20.0)
    t = np.arange(n) / SAMPLE_RATE
    return amplitude * np.sin(2.0 * np.pi * hz * t)


def test_a_weight_curve_is_unity_at_1khz():
    assert a_weight_curve(np.array([1000.0]))[0] == pytest.approx(1.0, abs=0.01)


def test_datasheet_reference_maps_to_94_dba():
    metrics = analyze_block(sine(-26.0, 1000.0), SAMPLE_RATE, REFERENCE)
    assert metrics.leq_a == pytest.approx(94.0, abs=0.1)
    assert metrics.dbfs == pytest.approx(-26.0, abs=0.1)


def test_a_weighting_at_100hz_matches_iec_curve():
    level_1k = weighted_dbfs(sine(-26.0, 1000.0), SAMPLE_RATE)
    level_100 = weighted_dbfs(sine(-26.0, 100.0), SAMPLE_RATE)
    # A-weighting a 100 Hz e' circa -19.1 dB rispetto a 1 kHz.
    assert level_100 - level_1k == pytest.approx(-19.1, abs=0.5)


def test_leq_is_energy_average_not_arithmetic():
    block = np.concatenate([sine(-50.0, 1000.0, 24000), sine(-40.0, 1000.0, 24000)])
    metrics = analyze_block(block, SAMPLE_RATE, REFERENCE)
    expected_dbfs = -42.41  # -50 + 10*log10((1+10)/2)
    assert metrics.leq_dbfs == pytest.approx(expected_dbfs, abs=0.5)


def test_min_max_detect_level_changes():
    block = np.concatenate([np.zeros(24000), sine(-40.0, 1000.0, 24000)])
    metrics = analyze_block(block, SAMPLE_RATE, REFERENCE)
    assert metrics.max_a - metrics.min_a > 20.0


@pytest.mark.parametrize("hz", [31.5, 53.0, 100.0, 1000.0, 4000.0])
def test_filter_follows_iec_curve(hz):
    expected = -26.0 + 20 * np.log10(a_weight_curve(np.array([hz]))[0])
    weighting = AWeighting(SAMPLE_RATE)
    weighting.process(sine(-26.0, hz))  # transitorio iniziale
    level = rms_dbfs(weighting.process(sine(-26.0, hz, 48000 * 2)))
    assert level == pytest.approx(expected, abs=0.7)


def test_infrasound_does_not_leak_into_level():
    weighting = AWeighting(SAMPLE_RATE)
    block = sine(-50.0, 7.0)
    analyze_block(block, SAMPLE_RATE, REFERENCE, weighting=weighting)
    metrics = analyze_block(block, SAMPLE_RATE, REFERENCE, weighting=weighting)
    assert metrics.leq_a < 5.0


def test_filter_is_continuous_across_blocks():
    signal = np.random.default_rng(3).standard_normal(9600)
    whole = AWeighting(SAMPLE_RATE).process(signal)
    split = AWeighting(SAMPLE_RATE)
    parts = np.concatenate([split.process(signal[:4000]), split.process(signal[4000:])])
    np.testing.assert_allclose(parts, whole, atol=1e-12)
