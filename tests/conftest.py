from __future__ import annotations

import pytest

from dbmeasure.config import load_config
from dbmeasure.storage import Store


@pytest.fixture
def config(tmp_path):
    return load_config(
        None,
        overrides={"storage": {"db_path": str(tmp_path / "measurements.db")}},
    )


@pytest.fixture
def store(config):
    instance = Store(
        config.storage.db_path,
        config.timezone,
        config.storage.auto_vacuum,
        config.retention.bucket_minutes,
    )
    instance.init_db()
    # Una connessione aperta, come in run_capture: scritture molto piu' veloci.
    keepalive = instance.connect()
    yield instance
    keepalive.close()
