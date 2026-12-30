from __future__ import annotations

from dbmeasure.audio import SimulatedSource
from dbmeasure.capture import _next_ts, run_capture
from dbmeasure.storage import Store


def test_capture_writes_one_row_per_block(config, store: Store):
    source = SimulatedSource(
        sample_rate=config.audio.sample_rate,
        block_samples=config.block_samples,
        level_dbfs=-50.0,
    )
    clock_value = 1763550000.0
    written = run_capture(
        config,
        source,
        store,
        max_blocks=3,
        realtime=False,
        clock=lambda: clock_value,
        sleep=lambda _: None,
    )
    assert written == 3
    rows = store.query_levels(clock_value - 10, clock_value + 10, "1s")
    assert [row["ts_utc"] for row in rows] == [
        int(clock_value),
        int(clock_value) + 1,
        int(clock_value) + 2,
    ]
    assert rows[0]["leq_a"] > 40.0


def test_timestamps_do_not_drift_from_clock():
    assert _next_ts(100, None) == 100
    assert _next_ts(100, 100) == 101
    assert _next_ts(100, 104) == 105
    assert _next_ts(100, 105) == 100  # troppo avanti: si riallinea
