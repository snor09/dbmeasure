from __future__ import annotations

import csv
import io
from datetime import date, time

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from dbmeasure.api import create_app
from dbmeasure.detect import Event
from dbmeasure.dsp import SampleMetrics
from dbmeasure.report import day_windows

HOUR = 3600


@pytest.fixture
def client(config, store):
    start, _ = store.day_bounds("2026-11-19")
    for hours, name, seconds, count in (
        (1, "Cane", 10, 4), (9, "Cane", 20, 6), (12, "Musica", 600, None),
        (23, "Cane", 30, 5), (26, "Cane", 40, 7), (30, "Altro", 5, None),
    ):
        ts = start + hours * HOUR
        store.save_event(Event(name, ts, ts + seconds, 70.0 + hours, 40.0, count, "Applause"))
    for ts in range(start + 23 * HOUR, start + 23 * HOUR + 30):
        store.insert_sample(ts, SampleMetrics(50.0, 45.0, 60.0, -50, -50))
    return TestClient(create_app(config, store))


def rows(response, delimiter=";"):
    assert response.status_code == 200
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=delimiter))


def export(client, kind, **query):
    query = {"start": "2026-11-19", "end": "2026-11-19", **query}
    return client.get(f"/export/{kind}", params=query)


def test_one_day_or_more_days(client):
    assert len(rows(export(client, "csv"))) == 1 + 4
    assert len(rows(export(client, "csv", end="2026-11-20"))) == 1 + 6


def test_hours_can_cross_midnight(client):
    night = rows(export(client, "csv", **{"from": "22:00", "to": "07:00"}))
    assert [row[0] for row in night[1:]] == [
        "2026-11-19 23:00:00", "2026-11-20 02:00:00", "2026-11-20 06:00:00"]
    morning = rows(export(client, "csv", **{"from": "08:00", "to": "12:00"}))
    assert [row[0] for row in morning[1:]] == ["2026-11-19 09:00:00"]
    evening = rows(export(client, "csv", **{"from": "22:00"}))
    assert len(evening) == 2


def test_sound_and_language(client):
    italian = rows(export(client, "csv", sound="Cane"))
    assert italian[1][2:] == ["Cane", "10", "4", "abbai", "71,0", "40,0"]
    english = rows(export(client, "csv", sound="Cane", lang="en"), ",")
    assert english[1][2:] == ["Dog", "10", "4", "barks", "71.0", "40.0"]


def test_excel_has_formulas_with_their_values(client):
    response = export(client, "xlsx", end="2026-11-20")
    assert 'filename="dbmeasure_2026-11-19_2026-11-20.xlsx"' in response.headers["Content-Disposition"]
    values = load_workbook(io.BytesIO(response.content), data_only=True)
    formulas = load_workbook(io.BytesIO(response.content))
    assert values.sheetnames == ["Riepilogo", "Per giorno", "Rumori", "Livelli"]
    assert [c.value for c in values["Riepilogo"][10]][:2] == ["Cane", 4]
    assert formulas["Riepilogo"]["B10"].value.startswith("=COUNTIFS(")
    assert [values["Per giorno"].cell(row, 2).value for row in (2, 3)] == [4, 2]
    assert values["Rumori"].max_row == 1 + 6
    assert values["Livelli"]["B2"].value == 50.0


def test_page_shows_and_escapes_the_data(client, store):
    start, _ = store.day_bounds("2026-11-19")
    store.save_event(Event("<b>x", start + 5, start + 9, 60.0, 40.0))
    page = export(client, "html").text
    assert "&lt;b&gt;x" in page and "<b>x" not in page
    assert "1 (4 abbai)" not in page and "3 (15 abbai)" in page
    assert "https://" not in page


@pytest.mark.parametrize("kind", ["xlsx", "csv", "html"])
def test_empty_period(client, kind):
    assert export(client, kind, start="2020-01-01", end="2020-01-20").status_code == 200


def test_bad_periods(client):
    assert export(client, "csv", start="2026-11-20").status_code == 400
    assert export(client, "csv", start="2024-01-01").status_code == 400
    assert export(client, "csv", start="ieri").status_code == 422
    assert export(client, "pdf").status_code == 422


def test_windows_follow_daylight_saving(store):
    # In Italia il 25/10/2026 dura 25 ore.
    (_, (start, end)), = day_windows(store, date(2026, 10, 25), date(2026, 10, 25), None)
    assert end - start == 25 * HOUR
    (_, (start, end)), = day_windows(
        store, date(2026, 10, 24), date(2026, 10, 24), (time(22), time(7)))
    assert end - start == 10 * HOUR


def test_levels_include_seconds_not_yet_grouped(store):
    start, end = store.day_bounds("2026-11-19")
    for ts in range(start, start + 700):
        store.insert_sample(ts, SampleMetrics(50.0, 45.0, 60.0, -50, -50))
    store.aggregate_buckets(now_ts=start + 700)
    assert [p["n"] for p in store.levels_10m([(start, end)])] == [600, 100]
