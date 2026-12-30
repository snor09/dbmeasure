"""Interfaccia a riga di comando: capture, devices, sounds, serve, purge."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from .api import create_app
from .audio import FileSource, SourceError, list_input_devices, make_source
from .capture import run_capture
from .classify import italian_labels
from .config import Config, ConfigError, load_config
from .sounds import load_sounds
from .storage import Store

DEFAULT_CONFIG = "config.yaml"

log = logging.getLogger(__name__)


def _load(path: str, overrides: dict | None = None):
    config_path = Path(path)
    if not config_path.exists():
        if path == DEFAULT_CONFIG:
            return load_config(None, overrides)
        raise ConfigError(f"file di configurazione non trovato: {path}")
    return load_config(config_path, overrides)


def _seconds_to_purge(config: Config, now: datetime) -> float:
    hour, minute = map(int, config.retention.purge_time.split(":"))
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if due <= now:
        due += timedelta(days=1)
    return due.timestamp() - now.timestamp()


def _purge_daily(config: Config, store: Store) -> None:
    """Applica la ritenzione ogni giorno, senza bisogno di un'attivita' pianificata."""
    while True:
        time.sleep(_seconds_to_purge(config, datetime.now(store.timezone)))
        try:
            result = store.purge(config.retention.raw_days, config.retention.bucket_months)
            log.info(
                "pulizia giornaliera: cancellati %d campioni e %d bucket",
                result["raw_rows_deleted"],
                result["bucket_rows_deleted"],
            )
        except Exception:
            log.exception("pulizia giornaliera non riuscita, si riprova domani")


def _show_sounds(word: str | None) -> None:
    if word:
        for label, italian in italian_labels().items():
            if word.lower() in f"{label}\n{italian}".lower():
                print(f"{italian}  ({label})")
        return
    for sound in load_sounds():
        print(f"{sound.name}: {', '.join(sound.labels)}")


def _stop(_signum: int, _frame: object) -> None:
    raise KeyboardInterrupt


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dbmeasure", description=__doc__)
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="percorso di config.yaml")
    sub = parser.add_subparsers(dest="command", required=True)

    capture = sub.add_parser("capture", help="acquisisce e registra i livelli")
    capture.add_argument(
        "--simulate", action="store_true", help="registra dati di prova, senza microfono"
    )
    capture.add_argument("--file", default=None, help="ascolta un file WAV, per prova")
    capture.add_argument("--blocks", type=int, default=None, help="numero di blocchi (test)")

    sub.add_parser("devices", help="elenca i microfoni disponibili")

    sounds = sub.add_parser("sounds", help="elenca i suoni riconosciuti o cerca etichette")
    sounds.add_argument("word", nargs="?", help="parola da cercare, es. gatto")

    serve = sub.add_parser("serve", help="avvia il webserver locale")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument(
        "--purge", action="store_true", help="applica anche la ritenzione ogni giorno"
    )

    purge = sub.add_parser("purge", help="applica la ritenzione")
    purge.add_argument("--dry-run", action="store_true", help="mostra cosa verrebbe cancellato")
    purge.add_argument("--months", type=int, default=None, help="override dei mesi di archivio")
    purge.add_argument("--raw-days", type=int, default=None, help="override dei giorni del grezzo")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%d/%m %H:%M:%S",
    )
    try:
        if args.command == "devices":
            for item in list_input_devices():
                mark = "*" if item["default"] else " "
                print(f"{mark} {item['index']:>3}  {item['name']}  ({item['channels']} canali)")
            return 0

        if args.command == "sounds":
            _show_sounds(args.word)
            return 0

        overrides: dict = {}
        if args.command == "purge" and (args.months is not None or args.raw_days is not None):
            retention = {}
            if args.months is not None:
                retention["bucket_months"] = args.months
            if args.raw_days is not None:
                retention["raw_days"] = args.raw_days
            overrides = {"retention": retention}

        config = _load(args.config, overrides)
        store = Store(
            config.storage.db_path,
            config.timezone,
            config.storage.auto_vacuum,
            config.retention.bucket_minutes,
        )

        if args.command == "capture":
            # SIGTERM ferma il servizio: si chiudono gli eventi in corso.
            signal.signal(signal.SIGTERM, _stop)
            if args.file:
                source = FileSource(args.file, 0)
                source.block_samples = source.sample_rate
            else:
                source = make_source(config, simulated=args.simulate)
            log.info("sorgente: %s", getattr(source, "name", args.file or "segnale di prova"))
            written = run_capture(config, source, store, max_blocks=args.blocks)
            log.info("scritti %d campioni in %s", written, config.storage.db_path)
            return 0

        if args.command == "serve":
            import uvicorn

            app = create_app(config, store)
            if args.purge:
                threading.Thread(target=_purge_daily, args=(config, store), daemon=True).start()
            uvicorn.run(
                app,
                host=args.host or config.web.host,
                port=args.port or config.web.port,
                log_level="info",
                log_config=None,
                # Una riga per ogni richiesta nasconderebbe i messaggi utili.
                access_log=False,
            )
            return 0

        if args.command == "purge":
            store.init_db()
            result = store.purge(
                config.retention.raw_days,
                config.retention.bucket_months,
                dry_run=args.dry_run,
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0

        raise ConfigError(f"comando sconosciuto: {args.command}")
    except ConfigError as exc:
        log.error("configurazione: %s", exc)
        return 2
    except SourceError as exc:
        log.error("audio: %s", exc)
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
