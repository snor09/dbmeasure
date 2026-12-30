from __future__ import annotations

import time

from fastapi.testclient import TestClient

from dbmeasure.api import create_app
from dbmeasure.detect import Event
from dbmeasure.dsp import SampleMetrics
from dbmeasure.storage import Store


def test_health_endpoint(config, store: Store):
    client = TestClient(create_app(config, store))
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["version"] == "0.1.0"
    assert isinstance(data["time_utc"], int)


def test_status_and_levels(config, store: Store):
    store.insert_sample(1000, SampleMetrics(55.0, 50.0, 60.0, -60.0, -60.0))
    client = TestClient(create_app(config, store))

    status = client.get("/api/status").json()
    assert status["retention"]["bucket_months"] == 12
    assert status["latest"]["leq_a"] == 55.0

    levels = client.get(
        "/api/levels", params={"start": 0, "end": 2000, "resolution": "1s"}
    ).json()
    assert levels["count"] == 1
    assert levels["points"][0]["leq_a"] == 55.0


def test_day_stats_endpoint(config, store: Store):
    start, _ = store.day_bounds("2026-11-19")
    store.insert_sample(start + 60, SampleMetrics(60.0, 58.0, 62.0, -60.0, -60.0))
    client = TestClient(create_app(config, store))
    data = client.get("/api/stats/day", params={"date": "2026-11-19"}).json()
    assert data["count"] == 1
    assert data["max_a"] == 62.0


def test_bad_requests(config, store: Store):
    client = TestClient(create_app(config, store))
    assert client.get("/api/levels", params={"resolution": "1m"}).status_code == 400
    assert client.get("/api/stats/day", params={"date": "19-11-2026"}).status_code == 400


def test_dashboard_is_served(config, store: Store):
    client = TestClient(create_app(config, store))
    response = client.get("/")
    assert response.status_code == 200
    assert "dBMeasure" in response.text


def test_events_endpoint(config, store: Store):
    start, _ = store.day_bounds("2026-11-19")
    ts = start + 9 * 3600
    store.save_event(Event("Cane", ts, ts + 12, 78.0, 40.0, 4, "Bark"))
    client = TestClient(create_app(config, store))
    data = client.get("/api/events", params={"date": "2026-11-19"}).json()
    (event,) = data["events"]
    assert (event["category"], event["count"], event["end_ts"]) == ("Cane", 4, ts + 12)
    assert client.get("/api/events", params={"date": "2026-11-20"}).json()["events"] == []
    assert client.get("/api/events", params={"date": "ieri"}).status_code == 400


def test_levels_include_the_sounds_of_the_period(config, store: Store):
    store.save_event(Event("Musica", 900, 1100, 70.0, 40.0))  # iniziato prima
    store.save_event(Event("Cane", 1500, 1510, 70.0, 40.0, 3))
    store.save_event(Event("Voci", 100, 1000, 70.0, 40.0))  # gia' finito
    store.save_event(Event("Cane", 3000, 3010, 70.0, 40.0, 3))  # dopo
    client = TestClient(create_app(config, store))
    data = client.get("/api/levels", params={"start": 1000, "end": 2000, "resolution": "1s"}).json()
    assert [(e["category"], e["start_ts"]) for e in data["events"]] == [("Musica", 900), ("Cane", 1500)]


def test_status_lists_sounds_and_what_is_heard_now(config, store: Store):
    now = int(time.time())
    store.insert_sample(now, SampleMetrics(60, 50, 70, -40, -40))
    store.save_event(Event("Chitarra", now - 600, now - 2, 70.0, 40.0))
    store.save_event(Event("Cane", now - 500, now - 400, 70.0, 40.0, 3))
    data = TestClient(create_app(config, store)).get("/api/status").json()
    icons = {sound["name"]: sound["icon"] for sound in data["sounds"]}
    assert icons["Cane"] and icons["Chitarra"] and icons["Altro"]
    assert data["active_sounds"] == ["Chitarra"]


def test_status_reports_stopped_capture(config, store: Store):
    client = TestClient(create_app(config, store))
    assert client.get("/api/status").json()["capture_active"] is False
    now = int(time.time())
    store.insert_sample(now - 3600, SampleMetrics(55.0, 50.0, 60.0, -60.0, -60.0))
    assert client.get("/api/status").json()["capture_active"] is False
    store.insert_sample(now, SampleMetrics(55.0, 50.0, 60.0, -60.0, -60.0))
    assert client.get("/api/status").json()["capture_active"] is True
