from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from dbmeasure.detect import Event
from dbmeasure.dsp import SampleMetrics
from dbmeasure.storage import Store, month_cutoff


def metrics(level: float = 55.0) -> SampleMetrics:
    return SampleMetrics(leq_a=level, min_a=level - 2, max_a=level + 2, dbfs=-60.0, leq_dbfs=-60.0)


def insert_many(store: Store, rows) -> None:
    """Righe (ts, leq, min, max) in una sola transazione."""
    with store.connect() as conn:
        conn.executemany(
            "INSERT INTO samples(ts_utc, leq_a, dbfs, min_a, max_a) VALUES (?, ?, -60, ?, ?)",
            rows,
        )


def test_month_cutoff_uses_calendar_months():
    now = datetime(2026, 11, 19, tzinfo=ZoneInfo("Europe/Rome"))
    assert month_cutoff(now, 6).date().isoformat() == "2026-05-01"
    assert month_cutoff(now, 12).date().isoformat() == "2025-11-01"


def test_insert_query_and_day_stats(store: Store):
    start, _ = store.day_bounds("2026-11-19")
    for i in range(100):
        store.insert_sample(start + 60 + i * 60, metrics(50.0 + i / 10))
    assert store.latest()["leq_a"] == 50.0 + 99 / 10

    points = store.query_levels(start, start + 86400, resolution="1s")
    assert len(points) == 100

    stats = store.stats_day("2026-11-19")
    assert stats["count"] == 100
    assert stats["source"] == "samples"
    assert stats["min_a"] == 48.0
    assert stats["max_a"] == 50.0 + 99 / 10 + 2
    assert stats["leq_a"] > stats["l50"]


def test_aggregate_buckets(store: Store):
    base = 1763500800  # qualsiasi timestamp allineato a 10 minuti
    base = base - (base % 600)
    insert_many(store, [(base + i, 60.0, 58.0, 62.0) for i in range(600)])
    inserted = store.aggregate_buckets(now_ts=base + 700)
    assert inserted == 1
    rows = store.query_levels(base - 1, base + 700, resolution="10m")
    assert len(rows) == 1
    assert rows[0]["leq_a"] == 60.0


def test_purge_dry_run_does_not_delete(store: Store):
    now = int(time.time())
    store.insert_sample(now - 20 * 86400, metrics())
    store.insert_sample(now - 60, metrics())
    result = store.purge(raw_days=15, bucket_months=12, now_ts=now, dry_run=True)
    assert result["dry_run"] is True
    assert result["raw_rows_to_delete"] == 1
    assert store.latest() is not None
    assert store.query_levels(now - 30 * 86400, now, "1s")[0]["ts_utc"] == now - 20 * 86400


def test_purge_deletes_only_old_rows(store: Store):
    now = int(time.time())
    old = now - 20 * 86400
    recent = now - 60
    store.insert_sample(old, metrics())
    store.insert_sample(recent, metrics())
    result = store.purge(raw_days=15, bucket_months=12, now_ts=now)
    assert result["raw_rows_deleted"] == 1
    rows = store.query_levels(now - 30 * 86400, now + 1, "1s")
    assert [row["ts_utc"] for row in rows] == [recent]


def test_db_size_is_positive(store: Store):
    assert store.db_size_bytes() > 0


def test_buckets_keep_real_peaks(store: Store):
    base = 1763500800
    insert_many(
        store, [(base + i, 50.0, 45.0, 85.0 if i == 5 else 52.0) for i in range(600)]
    )
    store.aggregate_buckets(now_ts=base + 700)
    with store.connect() as conn:
        row = conn.execute("SELECT min_a, max_a FROM buckets_10m").fetchone()
    assert tuple(row) == (45.0, 85.0)


def test_incremental_aggregation_and_full_scan(store: Store):
    base = 1763500800
    store.insert_sample(base + 600, metrics())
    assert store.aggregate_buckets(now_ts=base + 1200) == 1
    store.insert_sample(base, metrics())  # buco precedente
    store.insert_sample(base + 1200, metrics())
    assert store.aggregate_buckets(now_ts=base + 1800) == 1
    assert store.aggregate_buckets(now_ts=base + 1800, full=True) == 1


def test_purge_aggregates_before_deleting(store: Store):
    now = int(time.time())
    old = (now - 20 * 86400) // 600 * 600
    for i in range(10):
        store.insert_sample(old + i, metrics())
    store.purge(raw_days=15, bucket_months=12, now_ts=now)
    assert len(store.query_levels(old, old, "10m")) == 1


def fill(store: Store, now: int) -> None:
    with store.connect() as conn:
        conn.executemany(
            "INSERT INTO samples VALUES (?, 50.5, -60.5, 45.5, 55.5)",
            ((now - 20 * 86400 + i,) for i in range(20000)),
        )


def pragma(store: Store, name: str) -> int:
    with store.connect() as conn:
        return conn.execute(f"PRAGMA {name}").fetchone()[0]


def test_purge_shrinks_database(store: Store):
    now = int(time.time())
    fill(store, now)
    before = pragma(store, "page_count")
    store.purge(raw_days=15, bucket_months=12, now_ts=now)
    assert pragma(store, "freelist_count") == 0
    assert pragma(store, "page_count") < before / 5


def test_purge_converts_old_database(tmp_path):
    path = tmp_path / "old.db"
    old = Store(path, auto_vacuum="none")
    old.init_db()
    now = int(time.time())
    fill(old, now)
    store = Store(path)
    assert pragma(store, "auto_vacuum") == 0
    store.purge(raw_days=15, bucket_months=12, now_ts=now)
    assert pragma(store, "auto_vacuum") == 2
    assert pragma(store, "freelist_count") == 0


def test_downsampling_keeps_peaks(store: Store):
    insert_many(
        store, [(1000 + i, 50.0, 45.0, 90.0 if i == 777 else 52.0) for i in range(1000)]
    )
    points = store.query_levels(0, 5000, "1s", max_points=100)
    assert len(points) == 100
    assert points[77]["max_a"] == 90.0
    assert points[0]["leq_a"] == pytest.approx(50.0)


def test_old_events_are_purged(store: Store):
    now = int(time.time())
    store.save_event(Event("Cane", now - 800 * 86400, now - 800 * 86400 + 5, 80.0, 40.0))
    store.save_event(Event("Cane", now, now + 5, 80.0, 40.0))
    store.purge(raw_days=15, bucket_months=12, now_ts=now)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
