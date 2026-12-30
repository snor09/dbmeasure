"""Persistenza SQLite, aggregazione a bucket e policy di ritenzione."""

from __future__ import annotations

import logging
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from .detect import Event
from .dsp import SampleMetrics

log = logging.getLogger(__name__)

SCHEMA_VERSION = "1"

# Periodo [inizio, fine) in secondi UTC.
Window = tuple[int, int]

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    ts_utc INTEGER PRIMARY KEY,
    leq_a  REAL NOT NULL,
    dbfs   REAL NOT NULL,
    min_a  REAL NOT NULL,
    max_a  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS buckets_10m (
    ts_utc INTEGER PRIMARY KEY,
    leq_a  REAL NOT NULL,
    min_a  REAL NOT NULL,
    max_a  REAL NOT NULL,
    l10    REAL NOT NULL,
    l50    REAL NOT NULL,
    l90    REAL NOT NULL,
    n      INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    start_ts     INTEGER NOT NULL,
    category     TEXT NOT NULL,
    end_ts       INTEGER NOT NULL,
    max_a        REAL NOT NULL,
    background_a REAL NOT NULL,
    count        INTEGER,
    detail       TEXT NOT NULL,
    PRIMARY KEY (start_ts, category)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def energy_average(
    values: np.ndarray | list[float], weights: np.ndarray | list[int] | None = None
) -> float:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        return -120.0
    return float(10.0 * np.log10(np.average(np.power(10.0, arr / 10.0), weights=weights)))


def month_cutoff(now: datetime, months: int) -> datetime:
    """Primo giorno del mese che dista `months` mesi da `now`."""
    total = now.year * 12 + (now.month - 1) - months
    year, month_index = divmod(total, 12)
    return datetime(year, month_index + 1, 1, tzinfo=now.tzinfo)


class Store:
    def __init__(
        self,
        db_path: str | Path,
        timezone_name: str = "Europe/Rome",
        auto_vacuum: str = "incremental",
        bucket_minutes: int = 10,
    ) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.timezone = ZoneInfo(timezone_name)
        self.auto_vacuum = auto_vacuum
        self.bucket_minutes = bucket_minutes

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        mode = {"incremental": "INCREMENTAL", "full": "FULL", "none": "NONE"}[
            self.auto_vacuum
        ]
        # Su un DB nuovo auto_vacuum vale solo se impostato prima del WAL.
        conn.execute(f"PRAGMA auto_vacuum={mode}")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )

    def meta_get(self, key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else None

    def meta_set(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def insert_sample(self, ts_utc: int, metrics: SampleMetrics) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO samples(ts_utc, leq_a, dbfs, min_a, max_a) "
                "VALUES (?, ?, ?, ?, ?)",
                (int(ts_utc), metrics.leq_a, metrics.dbfs, metrics.min_a, metrics.max_a),
            )

    def save_event(self, event: Event) -> None:
        """Inserisce l'evento o aggiorna quello ancora in corso."""
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO events"
                "(start_ts, category, end_ts, max_a, background_a, count, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    event.start_ts,
                    event.category,
                    event.end_ts,
                    event.max_a,
                    event.background_a,
                    event.count,
                    event.detail,
                ),
            )

    def events_day(self, date_str: str) -> dict[str, Any]:
        """Eventi iniziati in un giorno locale, dal primo all'ultimo."""
        start, end = self.day_bounds(date_str)
        return {"date": date_str, "start": start, "end": end, "events": self.events([(start, end)])}

    def events(self, windows: list[Window]) -> list[dict[str, Any]]:
        """Eventi iniziati in uno dei periodi [inizio, fine)."""
        with self.connect() as conn:
            rows = [
                row
                for window in windows
                for row in conn.execute(
                    "SELECT category, start_ts, end_ts, max_a, background_a, count, detail "
                    "FROM events WHERE start_ts >= ? AND start_ts < ? ORDER BY start_ts",
                    window,
                )
            ]
        return [
            {
                **dict(row),
                "max_a": round(row["max_a"], 1),
                "background_a": round(row["background_a"], 1),
            }
            for row in rows
        ]

    def sounds_between(self, start: int, end: int) -> list[dict[str, Any]]:
        """Suoni in corso in qualche momento del periodo, anche se iniziati prima."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT category, start_ts, end_ts FROM events "
                # Il limite inferiore usa la chiave primaria ed evita di leggere tutto.
                "WHERE start_ts BETWEEN ? AND ? AND end_ts > ? ORDER BY start_ts",
                (start - 86400, end, start),
            ).fetchall()
        return [dict(row) for row in rows]

    def active_events(self, since: int) -> list[str]:
        """Suoni sentiti dopo `since`."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT category FROM events WHERE end_ts >= ? AND start_ts >= ?",
                # Il secondo limite usa la chiave primaria ed evita di leggere tutto.
                (since, since - 86400),
            ).fetchall()
        return [row["category"] for row in rows]

    def latest(self) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT ts_utc, leq_a, dbfs, min_a, max_a FROM samples "
                "ORDER BY ts_utc DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None

    def query_levels(
        self,
        start: int,
        end: int,
        resolution: str = "10m",
        limit: int = 10000,
        max_points: int | None = None,
    ) -> list[dict[str, Any]]:
        """Serie temporale; con max_points raggruppa conservando i picchi."""
        if resolution not in ("1s", "10m"):
            raise ValueError("resolution deve essere '1s' o '10m'")
        table = "samples" if resolution == "1s" else "buckets_10m"
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT ts_utc, leq_a, max_a FROM {table} "
                "WHERE ts_utc BETWEEN ? AND ? ORDER BY ts_utc DESC LIMIT ?",
                (int(start), int(end), int(limit)),
            ).fetchall()
        rows.reverse()
        if max_points is None or len(rows) <= max_points:
            return [dict(row) for row in rows]
        step = -(-len(rows) // max_points)
        points = []
        for first in range(0, len(rows), step):
            group = rows[first : first + step]
            points.append(
                {
                    "ts_utc": group[0]["ts_utc"],
                    "leq_a": energy_average([row["leq_a"] for row in group]),
                    "max_a": max(row["max_a"] for row in group),
                }
            )
        return points

    def day_bounds(self, date_str: str) -> tuple[int, int]:
        day = datetime.strptime(date_str, "%Y-%m-%d").date()
        start = datetime(day.year, day.month, day.day, tzinfo=self.timezone)
        end = start + timedelta(days=1)
        return int(start.timestamp()), int(end.timestamp())

    def stats_day(self, date_str: str) -> dict[str, Any]:
        return {"date": date_str, **self.stats([self.day_bounds(date_str)])}

    def stats(self, windows: list[Window]) -> dict[str, Any]:
        """Leq, estremi e percentili dei periodi [inizio, fine)."""
        with self.connect() as conn:
            # Contare i valori uguali (al centesimo) evita di leggere milioni di righe.
            samples = [
                row
                for window in windows
                for row in conn.execute(
                    "SELECT ROUND(leq_a, 2) AS leq_a, MIN(min_a) AS min_a, "
                    "MAX(max_a) AS max_a, COUNT(*) AS n FROM samples "
                    "WHERE ts_utc >= ? AND ts_utc < ? GROUP BY ROUND(leq_a, 2)",
                    window,
                )
            ]
            buckets = [
                row
                for window in windows
                for row in conn.execute(
                    "SELECT leq_a, min_a, max_a, n FROM buckets_10m "
                    "WHERE ts_utc >= ? AND ts_utc < ?",
                    window,
                )
            ]
        rows, source = samples, "samples"
        repeats = [row["n"] for row in samples]
        # I dati a 1 s sono piu' precisi, finche' la ritenzione non li
        # ha cancellati (anche solo in parte).
        if sum(row["n"] for row in buckets) > sum(repeats):
            rows, source = buckets, "buckets_10m"
            repeats = [1] * len(buckets)
        if not rows:
            empty = dict.fromkeys(("leq_a", "min_a", "max_a", "l10", "l50", "l90"))
            return {"count": 0, "source": source, **empty}
        levels = np.asarray([row["leq_a"] for row in rows], dtype=np.float64)
        values = np.repeat(levels, repeats)
        l90, l50, l10 = np.percentile(values, (10, 50, 90))
        return {
            "count": int(values.size),
            "source": source,
            "leq_a": round(energy_average(levels, [row["n"] for row in rows]), 2),
            "min_a": round(min(row["min_a"] for row in rows), 2),
            "max_a": round(max(row["max_a"] for row in rows), 2),
            "l10": round(float(l10), 2),
            "l50": round(float(l50), 2),
            "l90": round(float(l90), 2),
        }

    def levels_10m(self, windows: list[Window]) -> list[dict[str, Any]]:
        """Livelli ogni 10 minuti, compresi gli ultimi secondi non ancora aggregati."""
        step = self.bucket_minutes * 60
        points: list[dict[str, Any]] = []
        with self.connect() as conn:
            last = conn.execute("SELECT MAX(ts_utc) AS ts FROM buckets_10m").fetchone()["ts"]
            fresh = 0 if last is None else last + step
            for start, end in windows:
                points += map(dict, conn.execute(
                    "SELECT ts_utc, leq_a, min_a, max_a, n FROM buckets_10m "
                    "WHERE ts_utc >= ? AND ts_utc < ? ORDER BY ts_utc",
                    (start, end),
                ))
                groups: dict[int, list[sqlite3.Row]] = {}
                for row in conn.execute(
                    "SELECT ts_utc, leq_a, min_a, max_a FROM samples "
                    "WHERE ts_utc >= ? AND ts_utc < ? ORDER BY ts_utc",
                    (max(start, fresh), end),
                ):
                    groups.setdefault(row["ts_utc"] // step * step, []).append(row)
                points += (
                    {
                        "ts_utc": max(ts, start),
                        "leq_a": energy_average([r["leq_a"] for r in rows]),
                        "min_a": min(r["min_a"] for r in rows),
                        "max_a": max(r["max_a"] for r in rows),
                        "n": len(rows),
                    }
                    for ts, rows in groups.items()
                )
        return points

    def aggregate_buckets(self, now_ts: int | None = None, full: bool = False) -> int:
        """Aggrega i periodi completi non ancora presenti in buckets_10m.

        Di norma guarda solo i dati successivi all'ultimo bucket; con
        full=True cerca buchi in tutto lo storico a 1 s (piu' lento).
        """
        now = int(now_ts if now_ts is not None else time.time())
        bucket_seconds = self.bucket_minutes * 60
        with self.connect() as conn:
            last = conn.execute("SELECT MAX(ts_utc) AS ts FROM buckets_10m").fetchone()["ts"]
            since = 0 if full or last is None else last + bucket_seconds
            candidates = conn.execute(
                "SELECT DISTINCT (ts_utc / ?) * ? AS bucket FROM samples "
                "WHERE ts_utc >= ? "
                "AND (ts_utc / ?) * ? NOT IN (SELECT ts_utc FROM buckets_10m)",
                (bucket_seconds, bucket_seconds, since, bucket_seconds, bucket_seconds),
            ).fetchall()
            inserted = 0
            for row in candidates:
                start = int(row["bucket"])
                if start + bucket_seconds > now:
                    continue
                samples = conn.execute(
                    "SELECT leq_a, min_a, max_a FROM samples WHERE ts_utc >= ? AND ts_utc < ?",
                    (start, start + bucket_seconds),
                ).fetchall()
                values = np.asarray([r["leq_a"] for r in samples], dtype=np.float64)
                conn.execute(
                    "INSERT OR REPLACE INTO buckets_10m"
                    "(ts_utc, leq_a, min_a, max_a, l10, l50, l90, n) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        start,
                        energy_average(values),
                        min(r["min_a"] for r in samples),
                        max(r["max_a"] for r in samples),
                        float(np.percentile(values, 90)),
                        float(np.percentile(values, 50)),
                        float(np.percentile(values, 10)),
                        int(values.size),
                    ),
                )
                inserted += 1
        return inserted

    def purge(
        self,
        raw_days: int,
        bucket_months: int,
        now_ts: int | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Cancella i dati oltre la ritenzione configurata."""
        now = datetime.fromtimestamp(
            now_ts if now_ts is not None else time.time(), tz=self.timezone
        )
        raw_cutoff_dt = now - timedelta(days=raw_days)
        bucket_cutoff_dt = month_cutoff(now, bucket_months)
        raw_cutoff = int(raw_cutoff_dt.timestamp())
        bucket_cutoff = int(bucket_cutoff_dt.timestamp())
        if not dry_run:
            # Prima si aggrega, altrimenti i secondi cancellati si perdono.
            self.aggregate_buckets(int(now.timestamp()), full=True)

        with self.connect() as conn:
            raw_count = int(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM samples WHERE ts_utc < ?", (raw_cutoff,)
                ).fetchone()["n"]
            )
            bucket_count = int(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM buckets_10m WHERE ts_utc < ?",
                    (bucket_cutoff,),
                ).fetchone()["n"]
            )

            event_count = int(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM events WHERE start_ts < ?", (bucket_cutoff,)
                ).fetchone()["n"]
            )

            result: dict[str, Any] = {
                "dry_run": dry_run,
                "raw_cutoff_utc": raw_cutoff,
                "bucket_cutoff_utc": bucket_cutoff,
                "raw_rows_to_delete": raw_count,
                "bucket_rows_to_delete": bucket_count,
                "event_rows_to_delete": event_count,
                "estimated_bytes": raw_count * 48 + bucket_count * 80,
                "raw_rows_deleted": 0,
                "bucket_rows_deleted": 0,
            }
            if dry_run:
                return result

            deleted_raw = 0
            while True:
                cursor = conn.execute(
                    "DELETE FROM samples WHERE ts_utc IN "
                    "(SELECT ts_utc FROM samples WHERE ts_utc < ? LIMIT 10000)",
                    (raw_cutoff,),
                )
                if cursor.rowcount == 0:
                    break
                deleted_raw += cursor.rowcount
                conn.commit()

            deleted_buckets = 0
            while True:
                cursor = conn.execute(
                    "DELETE FROM buckets_10m WHERE ts_utc IN "
                    "(SELECT ts_utc FROM buckets_10m WHERE ts_utc < ? LIMIT 10000)",
                    (bucket_cutoff,),
                )
                if cursor.rowcount == 0:
                    break
                deleted_buckets += cursor.rowcount
                conn.commit()

            conn.execute("DELETE FROM events WHERE start_ts < ?", (bucket_cutoff,))
            conn.commit()
            if self.auto_vacuum == "incremental":
                if conn.execute("PRAGMA auto_vacuum").fetchone()[0] != 2:
                    # DB creato prima della correzione: conversione una tantum.
                    self._convert_auto_vacuum(conn)
                # Con execute() Python si ferma alla prima pagina liberata.
                conn.executescript("PRAGMA incremental_vacuum;")

        result["raw_rows_deleted"] = deleted_raw
        result["bucket_rows_deleted"] = deleted_buckets
        self.meta_set("last_purge_at", str(now_ts if now_ts is not None else int(time.time())))
        return result

    @staticmethod
    def _convert_auto_vacuum(conn: sqlite3.Connection) -> None:
        try:
            conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
            conn.execute("VACUUM")
        except sqlite3.OperationalError as exc:
            log.warning("spazio non recuperato, si riprova al prossimo purge: %s", exc)

    def db_size_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            path = Path(str(self.path) + suffix)
            if path.exists():
                total += path.stat().st_size
        return total
