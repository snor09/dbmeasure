"""API JSON e dashboard locale."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import date as Date
from datetime import time as Clock
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .classify import italian_labels
from .config import Config
from .report import build_report, csv_report
from .report_page import html_report
from .report_xlsx import xlsx_report
from .sounds import OTHER, OTHER_ICON, load_sounds
from .storage import Store

# Oltre questa eta' dell'ultimo campione l'acquisizione e' considerata ferma.
STALE_SECONDS = 15
# Un evento in corso viene salvato ogni 5 secondi (detect.SAVE_SECONDS).
ACTIVE_SECONDS = 8

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
STATIC_DIR = Path(__file__).parent / "static"


class FreshStaticFiles(StaticFiles):
    """Il browser ricontrolla i file: dopo un aggiornamento non restano vecchi."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(config: Config, store: Store) -> FastAPI:
    app = FastAPI(title="dBMeasure", version="0.1.0")
    app.mount("/static", FreshStaticFiles(directory=STATIC_DIR), name="static")
    store.init_db()
    sounds = [
        {
            "name": s.name,
            "icon": s.icon,
            "count_as": s.count_as,
            "name_en": s.name_en,
            "count_as_en": s.count_as_en,
        }
        for s in load_sounds()
    ] if config.detection.enabled else []
    if sounds and config.detection.other:
        sounds.append({"name": OTHER, "icon": OTHER_ICON, "name_en": "Other"})

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/health")
    def health() -> dict[str, object]:
        """Probe leggero per monitoraggio: non tocca il database."""
        return {
            "status": "ok",
            "version": app.version,
            "time_utc": int(time.time()),
        }

    def live() -> dict[str, object]:
        latest = store.latest()
        active = latest is not None and time.time() - latest["ts_utc"] <= STALE_SECONDS
        sounding = store.active_events(latest["ts_utc"] - ACTIVE_SECONDS) if active else []
        return {"latest": latest, "capture_active": active, "active_sounds": sounding}

    @app.get("/api/status")
    def status() -> dict[str, object]:
        return {
            "version": app.version,
            "timezone": config.timezone,
            "calibration": {
                "reference_dbfs_at_94db": config.calibration.reference_dbfs_at_94db,
                "offset_db": config.calibration.offset_db,
            },
            "retention": {
                "raw_days": config.retention.raw_days,
                "bucket_minutes": config.retention.bucket_minutes,
                "bucket_months": config.retention.bucket_months,
                "purge_time": config.retention.purge_time,
            },
            "storage": {
                "db_path": str(config.storage.db_path),
                "size_bytes": store.db_size_bytes(),
            },
            "detection": vars(config.detection),
            "sounds": sounds,
            **live(),
        }

    @app.get("/api/levels")
    def levels(
        start: int | None = None,
        end: int | None = None,
        resolution: str = "10m",
        limit: int = 10000,
        max_points: int | None = None,
    ) -> dict[str, object]:
        if resolution not in ("1s", "10m"):
            raise HTTPException(status_code=400, detail="resolution deve essere 1s o 10m")
        if not 1 <= limit <= 100000:
            raise HTTPException(status_code=400, detail="limit deve essere tra 1 e 100000")
        if max_points is not None and max_points < 1:
            raise HTTPException(status_code=400, detail="max_points deve essere >= 1")
        now = int(time.time())
        end_ts = now if end is None else end
        start_ts = end_ts - 3600 if start is None else start
        if start_ts > end_ts:
            raise HTTPException(status_code=400, detail="start deve essere <= end")
        points = store.query_levels(start_ts, end_ts, resolution, limit, max_points)
        return {
            "start": start_ts,
            "end": end_ts,
            "resolution": resolution,
            "count": len(points),
            "points": points,
            "events": store.sounds_between(start_ts, end_ts),
        }

    @app.get("/api/stats/day")
    def stats_day(date: str) -> dict[str, object]:
        try:
            return store.stats_day(date)
        except ValueError:
            raise HTTPException(status_code=400, detail="date deve essere YYYY-MM-DD") from None

    @app.get("/api/labels")
    def labels() -> dict[str, str]:
        """Etichette del modello: inglese -> italiano."""
        return italian_labels()

    @app.get("/api/events")
    def events_day(date: str) -> dict[str, object]:
        try:
            return store.events_day(date)
        except ValueError:
            raise HTTPException(status_code=400, detail="date deve essere YYYY-MM-DD") from None

    @app.get("/export/{kind}")
    def export(
        kind: Literal["xlsx", "csv", "html"],
        start: Date,
        end: Date,
        from_hour: Annotated[Clock | None, Query(alias="from")] = None,
        to_hour: Annotated[Clock | None, Query(alias="to")] = None,
        sound: str = "",
        lang: Literal["it", "en"] = "it",
    ) -> Response:
        """Rumori e livelli di piu' giorni; `from` e `to` limitano ogni giorno a una fascia."""
        hours = None
        if from_hour is not None or to_hour is not None:
            hours = (from_hour or Clock(), to_hour or Clock())
        try:
            report = build_report(store, sounds, start, end, hours, sound, lang)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        if kind == "html":
            return HTMLResponse(html_report(report))
        content, media = (
            (csv_report(report), "text/csv; charset=utf-8")
            if kind == "csv"
            else (xlsx_report(report), XLSX_TYPE)
        )
        name = f"{report.filename}.{kind}"
        return Response(content, media_type=media, headers={
            "Content-Disposition": f'attachment; filename="{name}"'
        })

    @app.get("/api/stream")
    async def stream() -> StreamingResponse:
        async def events():
            while True:
                payload = json.dumps(live())
                yield f"data: {payload}\n\n"
                await asyncio.sleep(2.0)

        return StreamingResponse(events(), media_type="text/event-stream")

    return app
