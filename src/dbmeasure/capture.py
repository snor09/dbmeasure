"""Loop di acquisizione: dal blocco audio al record SQLite."""

from __future__ import annotations

import logging
import time
from typing import Callable

from .audio import AudioSource
from .config import Config
from .classify import Classifier, italian_labels
from .detect import SoundDetector, Update
from .dsp import AWeighting, analyze_block
from .sounds import Sound, load_sounds
from .storage import Store

log = logging.getLogger(__name__)

# Anticipo massimo dei timestamp sull'orologio prima di riallinearsi.
MAX_AHEAD_SECONDS = 5
# Ogni quanto scrivere nel log che tutto funziona.
REPORT_SECONDS = 600


def _next_ts(now: int, last: int | None) -> int:
    """Un timestamp diverso per blocco, senza allontanarsi dall'ora reale."""
    if last is None or now > last or last + 1 - now > MAX_AHEAD_SECONDS:
        return now
    return last + 1


def _start_detection(
    config: Config, sample_rate: int
) -> tuple[SoundDetector, Classifier, dict[str, Sound]] | None:
    if not config.detection.enabled:
        return None
    sounds = load_sounds()
    try:
        classifier = Classifier(sample_rate)
    except (ImportError, OSError, ValueError) as exc:
        log.error("riconoscimento non disponibile, registro solo i livelli: %s", exc)
        return None
    log.info("suoni riconosciuti: %s", ", ".join(s.name for s in sounds) or "nessuno")
    return SoundDetector(config.detection, sounds), classifier, {s.name: s for s in sounds}


def _describe(update: Update, sounds: dict[str, Sound]) -> str:
    event = update.event
    sound = sounds.get(event.category)
    name = event.category
    if sound is None:
        name += f" ({italian_labels().get(event.detail, event.detail)})"
    if update.phase == "start":
        return f"{name}: inizio, {event.max_a:.0f} dBA (fondo {event.background_a:.0f})"
    count = f", {event.count} {sound.count_as}" if sound and event.count else ""
    seconds = event.end_ts - event.start_ts
    return f"{name}: fine, durata {seconds} s{count}, picco {event.max_a:.0f} dBA"


def run_capture(
    config: Config,
    source: AudioSource,
    store: Store,
    max_blocks: int | None = None,
    realtime: bool = True,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Acquisisce blocchi, scrive un campione al secondo e gli eventi.

    Con realtime=False non si addormenta tra i blocchi: usato dai test.
    Restituisce il numero di campioni scritti.
    """
    store.init_db()
    weighting = AWeighting(source.sample_rate)
    detection = _start_detection(config, source.sample_rate)
    levels: list[float] = []

    def record(updates: list[Update]) -> None:
        for update in updates:
            store.save_event(update.event)
            if update.phase != "update":
                log.info(_describe(update, detection[2]))

    paced = getattr(source, "paced", False)
    written = 0
    lost = 0
    last_ts: int | None = None

    # Una connessione sempre aperta evita che SQLite svuoti e ricrei il file
    # WAL a ogni scrittura, cioe' ogni secondo: meno usura della microSD.
    keepalive = store.connect()
    try:
        store.aggregate_buckets(int(clock()), full=True)
        while max_blocks is None or written < max_blocks:
            block = source.read_block()
            metrics = analyze_block(
                block,
                source.sample_rate,
                config.calibration.reference_dbfs_at_94db,
                config.calibration.offset_db,
                weighting=weighting,
            )

            ts = _next_ts(int(clock()), last_ts)
            store.insert_sample(ts, metrics)
            last_ts = ts
            written += 1

            if detection is not None:
                detector, classifier, _ = detection
                classifier.feed(block)
                record(detector.process(ts, metrics.levels, classifier.scores))

            levels.append(metrics.leq_a)
            if len(levels) == REPORT_SECONDS:
                log.info(
                    "in ascolto: ultimi %d minuti tra %.0f e %.0f dBA",
                    REPORT_SECONDS // 60,
                    min(levels),
                    max(levels),
                )
                levels.clear()

            if written % 60 == 0:
                store.aggregate_buckets(int(clock()))
                overflow = getattr(source, "overflow_count", 0)
                if overflow > lost:
                    log.warning("blocchi audio persi o incompleti: %d", overflow - lost)
                    lost = overflow

            if realtime and not paced:
                sleep(1.0 - (clock() % 1.0))
        store.aggregate_buckets(int(clock()))
    finally:
        source.close()
        if detection is not None:
            record(detection[0].close())
        keepalive.close()
    return written
