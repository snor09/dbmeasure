from __future__ import annotations

from datetime import datetime

from dbmeasure.cli import _seconds_to_purge


def test_purge_is_scheduled_at_the_configured_time(config, store):
    before = datetime(2026, 12, 1, 3, 0, tzinfo=store.timezone)
    after = datetime(2026, 12, 1, 4, 0, tzinfo=store.timezone)
    assert _seconds_to_purge(config, before) == 1800
    assert _seconds_to_purge(config, after) == 23.5 * 3600
