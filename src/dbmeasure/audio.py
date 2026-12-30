"""Sorgenti audio astratte.

MicrophoneSource legge un microfono reale su Windows e Linux;
SimulatedSource e FileSource servono per prove e test senza hardware.
"""

from __future__ import annotations

import math
import queue
import threading
import wave
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from .config import Config
from .dsp import MIN_DBFS


class SourceError(RuntimeError):
    """Microfono assente, non apribile o scollegato."""


class AudioSource(Protocol):
    sample_rate: int

    def read_block(self) -> np.ndarray:
        ...

    def close(self) -> None:
        ...


class SimulatedSource:
    """Sorgente sintetica deterministic: utile per i test su Windows."""

    def __init__(
        self,
        sample_rate: int,
        block_samples: int,
        level_dbfs: float = -50.0,
        tone_hz: float = 1000.0,
        noise_dbfs: float | None = None,
        seed: int = 0,
    ) -> None:
        self.sample_rate = sample_rate
        self.block_samples = block_samples
        self.level_dbfs = level_dbfs
        self.tone_hz = tone_hz
        self.noise_dbfs = noise_dbfs
        self._rng = np.random.default_rng(seed)
        self._phase_samples = 0
        self.amplitude = (
            0.0
            if level_dbfs <= MIN_DBFS
            else math.sqrt(2.0) * 10.0 ** (level_dbfs / 20.0)
        )
        self.noise_amplitude = (
            0.0
            if noise_dbfs is None or noise_dbfs <= MIN_DBFS
            else math.sqrt(2.0) * 10.0 ** (noise_dbfs / 20.0)
        )

    def read_block(self) -> np.ndarray:
        n = self.block_samples
        positions = self._phase_samples + np.arange(n)
        self._phase_samples += n
        t = positions / self.sample_rate
        block = self.amplitude * np.sin(2.0 * np.pi * self.tone_hz * t)
        if self.noise_amplitude > 0.0:
            block = block + self.noise_amplitude * self._rng.standard_normal(n)
        return np.clip(block, -1.0, 1.0).astype(np.float32)

    def close(self) -> None:
        return None


class FileSource:
    """Legge un file WAV PCM a 16 o 32 bit, in loop se richiesto."""

    def __init__(
        self,
        path: str | Path,
        block_samples: int,
        channel: int = 0,
        loop: bool = True,
    ) -> None:
        self.path = Path(path)
        self.block_samples = block_samples
        self.channel = channel
        self.loop = loop
        self._file = wave.open(str(self.path), "rb")
        self.sample_rate = self._file.getframerate()
        self._channels = self._file.getnchannels()
        self._sampwidth = self._file.getsampwidth()
        if self._sampwidth not in (2, 4):
            raise ValueError("supportati solo WAV PCM a 16 o 32 bit")
        if not 0 <= channel < self._channels:
            raise ValueError("canale non presente nel file WAV")

    def read_block(self) -> np.ndarray:
        frames = self._file.readframes(self.block_samples)
        if len(frames) == 0 and self.loop:
            self._file.rewind()
            frames = self._file.readframes(self.block_samples)
        if len(frames) == 0:
            return np.zeros(self.block_samples, dtype=np.float32)

        dtype = "<i2" if self._sampwidth == 2 else "<i4"
        divisor = 32768.0 if self._sampwidth == 2 else 2147483648.0
        values = np.frombuffer(frames, dtype=dtype).astype(np.float32) / divisor
        values = values.reshape(-1, self._channels)[:, self.channel]
        if values.size < self.block_samples:
            values = np.pad(values, (0, self.block_samples - values.size))
        return values.astype(np.float32)

    def close(self) -> None:
        self._file.close()


def _sounddevice() -> Any:
    try:
        import sounddevice  # import ritardato: serve solo con un microfono vero
    except OSError as exc:
        raise SourceError(
            "PortAudio non trovato: su Linux eseguire "
            "'sudo apt install libportaudio2'"
        ) from exc
    return sounddevice


def list_input_devices() -> list[dict[str, Any]]:
    """Dispositivi di ingresso visti da PortAudio."""
    sd = _sounddevice()
    default = sd.default.device[0]
    return [
        {
            "index": index,
            "name": info["name"],
            "channels": info["max_input_channels"],
            "sample_rate": int(info["default_samplerate"]),
            "default": index == default,
        }
        for index, info in enumerate(sd.query_devices())
        if info["max_input_channels"] > 0
    ]


def select_device(device: str | int, devices: list[dict[str, Any]]) -> dict[str, Any]:
    """Sceglie il microfono: "auto", indice, oppure parte del nome.

    "auto" preferisce un dispositivo USB e altrimenti usa quello
    predefinito del sistema. "plughw:1,0" equivale a "hw:1,0", che e' la
    forma presente nei nomi PortAudio.
    """
    if not devices:
        raise SourceError("nessun microfono trovato: collegarlo e riprovare")

    wanted = str(device).strip().lower()
    if wanted == "auto":
        for item in devices:
            if "usb" in item["name"].lower():
                return item
        return next((item for item in devices if item["default"]), devices[0])
    if wanted.isdigit():
        matches = [item for item in devices if item["index"] == int(wanted)]
    else:
        wanted = wanted.replace("plughw:", "hw:")
        matches = [item for item in devices if wanted in item["name"].lower()]
    if not matches:
        raise SourceError(
            f"microfono {device!r} non trovato: vedere 'python -m dbmeasure devices'"
        )
    return matches[0]


class MicrophoneSource:
    """Microfono reale (USB o integrato) tramite PortAudio."""

    # read_block() attende gia' un secondo di audio: il loop non deve dormire.
    paced = True
    # Molti microfoni USB producono un "toc" all'accensione.
    WARMUP_BLOCKS = 2
    # Margine ampio: sui computer piccoli con blocchi fissi da 1 s e il buffer
    # predefinito si perdeva fino al 20% dell'audio.
    LATENCY_SECONDS = 1.0
    # Oltre questo ritardo si scarta l'audio: e' il lettore a essere fermo.
    MAX_QUEUED_SECONDS = 8

    def __init__(
        self,
        device: str | int,
        sample_rate: int,
        channel: int = 0,
        block_seconds: int = 1,
    ) -> None:
        sd = _sounddevice()
        info = select_device(device, list_input_devices())
        self.name = info["name"]
        # Alcune schede accettano solo il proprio numero di canali: se ne
        # aprono due quando ci sono, uno sui microfoni mono.
        channels = min(info["channels"], 2)
        if channel >= channels:
            raise SourceError(
                f"{self.name!r} ha un solo canale: impostare audio.channel a 0"
            )
        self.channel = channel
        self.sample_rate = self._supported_rate(sd, info, channels, sample_rate)
        self._block_samples = self.sample_rate * block_seconds
        self._queue: queue.Queue[np.ndarray] = queue.Queue()
        self._queued = 0  # campioni consegnati e non ancora letti
        self._lock = threading.Lock()
        self._pending = np.zeros(0, dtype=np.float32)
        self._overflow = 0
        self._to_skip = self.WARMUP_BLOCKS

        def callback(indata: np.ndarray, frames: int, _time: object, status: object) -> None:
            if status:
                self._overflow += 1
            with self._lock:
                if self._queued > self.MAX_QUEUED_SECONDS * self.sample_rate:
                    self._overflow += 1
                    return
                self._queued += len(indata)
            self._queue.put_nowait(indata[:, channel].copy())

        try:
            self._stream = sd.InputStream(
                device=info["index"],
                samplerate=self.sample_rate,
                channels=channels,
                dtype="float32",
                blocksize=0,  # dimensione scelta dal sistema, anche variabile
                latency=self.LATENCY_SECONDS,
                callback=callback,
            )
            self._stream.start()
        except sd.PortAudioError as exc:
            raise SourceError(f"impossibile aprire {self.name!r}: {exc}") from exc

    @staticmethod
    def _supported_rate(sd: Any, info: dict[str, Any], channels: int, wanted: int) -> int:
        for rate in (wanted, info["sample_rate"]):
            try:
                sd.check_input_settings(
                    device=info["index"], channels=channels, dtype="float32", samplerate=rate
                )
                return rate
            except (sd.PortAudioError, ValueError) as exc:
                error = exc
        raise SourceError(f"{info['name']!r} non utilizzabile: {error}")

    @property
    def overflow_count(self) -> int:
        """Blocchi persi o incompleti dall'avvio."""
        return self._overflow

    def read_block(self, timeout: float = 10.0) -> np.ndarray:
        while True:
            parts, size = [self._pending], len(self._pending)
            while size < self._block_samples:
                try:
                    part = self._queue.get(timeout=timeout)
                except queue.Empty:
                    raise SourceError(
                        f"{self.name!r} non invia piu' audio: scollegato?"
                    ) from None
                with self._lock:
                    self._queued -= len(part)
                parts.append(part)
                size += len(part)
            samples = np.concatenate(parts)
            block = samples[: self._block_samples]
            self._pending = samples[self._block_samples :]
            if self._to_skip == 0:
                return block
            self._to_skip -= 1

    def close(self) -> None:
        self._stream.stop()
        self._stream.close()


def make_source(config: Config, simulated: bool = False) -> AudioSource:
    """Costruisce la sorgente: il segnale sintetico si usa solo su richiesta."""
    if simulated:
        return SimulatedSource(
            sample_rate=config.audio.sample_rate,
            block_samples=config.block_samples,
            level_dbfs=config.simulation.level_dbfs,
            tone_hz=config.simulation.tone_hz,
        )
    if config.audio.device is None:
        raise SourceError(
            "audio.device non impostato: usare \"auto\", oppure --simulate per dati di prova"
        )
    return MicrophoneSource(
        device=config.audio.device,
        sample_rate=config.audio.sample_rate,
        channel=config.audio.channel,
        block_seconds=config.audio.block_seconds,
    )
