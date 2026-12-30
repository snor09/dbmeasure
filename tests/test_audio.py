from __future__ import annotations

import wave

import numpy as np
import pytest

from dbmeasure import audio
from dbmeasure.audio import (
    FileSource,
    MicrophoneSource,
    SimulatedSource,
    SourceError,
    make_source,
    select_device,
)
from dbmeasure.config import load_config


def test_simulated_source_is_deterministic():
    first = SimulatedSource(48000, 4800, seed=7).read_block()
    second = SimulatedSource(48000, 4800, seed=7).read_block()
    assert first.shape == (4800,)
    np.testing.assert_array_equal(first, second)


def test_simulated_source_level():
    source = SimulatedSource(48000, 48000, level_dbfs=-26.0, tone_hz=1000.0)
    block = source.read_block()
    rms = float(np.sqrt(np.mean(block.astype(np.float64) ** 2)))
    assert 20 * np.log10(rms) == pytest.approx(-26.0, abs=0.1)


def test_file_source_reads_wav(tmp_path):
    path = tmp_path / "tone.wav"
    tone = SimulatedSource(48000, 48000, level_dbfs=-30.0, tone_hz=1000.0).read_block()
    pcm = np.clip(tone, -1.0, 1.0) * 32767
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(48000)
        wav.writeframes(pcm.astype("<i2").tobytes())

    source = FileSource(path, block_samples=48000)
    assert source.sample_rate == 48000
    block = source.read_block()
    rms = float(np.sqrt(np.mean(block.astype(np.float64) ** 2)))
    assert 20 * np.log10(rms) == pytest.approx(-30.0, abs=0.2)
    source.close()


def device(index, name, channels=1, default=False):
    return {"index": index, "name": name, "channels": channels,
            "sample_rate": 48000, "default": default}


DEVICES = [
    device(0, "bcm2835 Headphones: - (hw:0,0)", 2),
    device(1, "USB PnP Sound Device: Audio (hw:1,0)"),
    device(2, "default", 32, default=True),
]


def test_auto_prefers_usb_then_default():
    assert select_device("auto", DEVICES)["index"] == 1
    assert select_device("auto", [DEVICES[0], DEVICES[2]])["index"] == 2


@pytest.mark.parametrize("wanted", [1, "1", "pnp sound", "hw:1,0", "plughw:1,0"])
def test_device_by_index_or_name(wanted):
    assert select_device(wanted, DEVICES)["index"] == 1


def test_missing_microphone_is_an_error():
    with pytest.raises(SourceError):
        select_device("auto", [])
    with pytest.raises(SourceError):
        select_device("hw:9,0", DEVICES)


def test_simulation_only_on_request():
    config = load_config(None, overrides={"audio": {"device": None}})
    with pytest.raises(SourceError):
        make_source(config)
    assert isinstance(make_source(config, simulated=True), SimulatedSource)


class FakeStream:
    def __init__(self, fake, **options):
        self.fake, self.options = fake, options
        fake.stream = self

    def start(self):
        # Pezzi di dimensione irregolare, come li consegna PortAudio.
        rate, channels = self.options["samplerate"], self.options["channels"]
        ramp = np.arange(3 * rate + 100, dtype=np.float32)
        for part in np.array_split(ramp, 37):
            data = np.repeat(part[:, None], channels, axis=1)
            self.options["callback"](data, len(part), None, None)

    def stop(self): ...
    def close(self): ...


class FakeSoundDevice:
    """Microfono USB mono che accetta solo 44100 Hz."""

    PortAudioError = type("PortAudioError", (Exception,), {})
    default = type("Default", (), {"device": [0, 0]})

    def query_devices(self):
        return [{"name": "USB Mic", "max_input_channels": 1, "default_samplerate": 44100.0}]

    def check_input_settings(self, samplerate, channels, **_):
        if samplerate != 44100 or channels != 1:
            raise self.PortAudioError("Invalid sample rate")

    def InputStream(self, **options):
        return FakeStream(self, **options)


def test_mono_microphone_with_other_sample_rate(monkeypatch):
    fake = FakeSoundDevice()
    monkeypatch.setattr(audio, "_sounddevice", lambda: fake)
    source = MicrophoneSource("auto", 48000)
    assert source.sample_rate == 44100
    assert fake.stream.options["channels"] == 1
    block = source.read_block()
    assert block.shape == (44100,)
    # Saltati i primi due secondi, il terzo e' intero e senza buchi.
    assert np.array_equal(block, np.arange(2 * 44100, 3 * 44100))
    assert source.overflow_count == 0
    with pytest.raises(SourceError, match="scollegato"):
        source.read_block(timeout=0.01)
    with pytest.raises(SourceError, match="un solo canale"):
        MicrophoneSource("auto", 48000, channel=1)
