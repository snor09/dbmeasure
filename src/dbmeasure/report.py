"""Dati per l'esportazione: rumori e livelli di piu' giorni o di una fascia oraria."""

from __future__ import annotations

import csv
import io
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from .classify import italian_labels
from .sounds import OTHER
from .storage import Store, Window, energy_average

MAX_DAYS = 366

TEXTS = {
    "it": {
        "title": "Report dei rumori", "period": "Periodo", "hours": "Fascia oraria",
        "all_day": "giornata intera", "sound": "Suono", "all": "tutti", "created": "Creato il",
        "to": "al", "from_hour": "dalle", "to_hour": "alle",
        "summary": "Riepilogo", "events": "Rumori", "levels": "Livelli", "days": "Per giorno",
        "stats": "Livello sonoro", "level_10m": "Livello ogni 10 minuti",
        "level_day": "Livello di ogni giorno", "by_sound": "Per suono",
        "event_list": "Elenco dei rumori", "times": "Volte", "total": "Durata totale",
        "peak": "Picco (dBA)", "average": "Livello medio (dBA)", "minimum": "Minimo (dBA)",
        "maximum": "Massimo (dBA)", "background": "Fondo (dBA)", "start": "Inizio", "end": "Fine",
        "duration": "Durata", "count": "Conteggio", "detail": "Dettaglio", "day": "Giorno",
        "night": "Notte del", "when": "Quando", "time": "Ora", "sum": "Totale",
        "average_short": "Livello medio", "peak_short": "Picco",
        "L10": "superato per il 10% del tempo", "L50": "superato per metà del tempo",
        "L90": "superato per il 90% del tempo, il rumore di fondo",
        "no_events": "Nessun rumore registrato in questo periodo.",
        "no_levels": "Nessun livello registrato in questo periodo.",
        "too_many": "I rumori sono {n}: l'elenco completo è nell'esportazione Excel o CSV.",
        "print": "Stampa o salva in PDF",
        "note": "Misure indicative di un microfono domestico, non valide come perizia. "
                "I suoni sono riconosciuti in automatico e possono contenere errori. "
                "Ogni rumore è contato nel giorno e nella fascia in cui inizia.",
        "date_format": "%d/%m/%Y", "xlsx_date": "dd/mm/yyyy",
    },
    "en": {
        "title": "Sound report", "period": "Period", "hours": "Hours",
        "all_day": "whole day", "sound": "Sound", "all": "all", "created": "Created on",
        "to": "to", "from_hour": "from", "to_hour": "to",
        "summary": "Summary", "events": "Sounds", "levels": "Levels", "days": "By day",
        "stats": "Sound level", "level_10m": "Level every 10 minutes",
        "level_day": "Level of each day", "by_sound": "By sound",
        "event_list": "List of sounds", "times": "Times", "total": "Total duration",
        "peak": "Peak (dBA)", "average": "Average level (dBA)", "minimum": "Minimum (dBA)",
        "maximum": "Maximum (dBA)", "background": "Background (dBA)", "start": "Start", "end": "End",
        "duration": "Duration", "count": "Count", "detail": "Detail", "day": "Day",
        "night": "Night of", "when": "When", "time": "Time", "sum": "Total",
        "average_short": "Average level", "peak_short": "Peak",
        "L10": "exceeded for 10% of the time", "L50": "exceeded for half of the time",
        "L90": "exceeded for 90% of the time, the background noise",
        "no_events": "No sounds recorded in this period.",
        "no_levels": "No levels recorded in this period.",
        "too_many": "There are {n} sounds: the full list is in the Excel or CSV export.",
        "print": "Print or save as PDF",
        "note": "Approximate readings from a home microphone, not valid as an official survey. "
                "Sounds are recognised automatically and may contain errors. "
                "Each sound is counted in the day and hours in which it starts.",
        "date_format": "%d/%m/%Y", "xlsx_date": "dd/mm/yyyy",
    },
}


@dataclass(frozen=True)
class Report:
    text: dict[str, str]
    language: str
    windows: list[tuple[date, Window]]  # uno per giorno; di notte finisce il giorno dopo
    hours: tuple[time, time] | None
    sound: str  # nome da mostrare, vuoto se tutti
    created: datetime
    events: list[dict[str, Any]]
    levels: list[dict[str, Any]]
    stats: dict[str, Any]
    sounds: list[dict[str, Any]]
    days: list[dict[str, Any]]

    def local(self, ts: int) -> datetime:
        return datetime.fromtimestamp(ts, tz=self.created.tzinfo)

    @property
    def overnight(self) -> bool:
        return self.hours is not None and self.hours[1] <= self.hours[0] and self.hours[1] != time()

    @property
    def period_text(self) -> str:
        first, last = (d.strftime(self.text["date_format"]) for d in
                       (self.windows[0][0], self.windows[-1][0]))
        return first if first == last else f"{first} {self.text['to']} {last}"

    @property
    def hours_text(self) -> str:
        if self.hours is None:
            return self.text["all_day"]
        start, end = (h.strftime("%H:%M") for h in self.hours)
        return f"{self.text['from_hour']} {start} {self.text['to_hour']} {end}"

    @property
    def filename(self) -> str:
        first, last = self.windows[0][0], self.windows[-1][0]
        parts = ["dbmeasure", first.isoformat()]
        if last != first:
            parts.append(last.isoformat())
        if self.hours:
            parts += [h.strftime("%H%M") for h in self.hours]
        return "_".join(parts)


def day_windows(
    store: Store, start: date, end: date, hours: tuple[time, time] | None
) -> list[tuple[date, Window]]:
    """Un periodo per ogni giorno; se la fascia supera mezzanotte finisce il giorno dopo."""
    if end < start:
        raise ValueError("la data finale precede quella iniziale")
    if (end - start).days >= MAX_DAYS:
        raise ValueError(f"al massimo {MAX_DAYS} giorni")
    opening, closing = hours or (time(), time())
    windows = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        last = day if closing > opening else day + timedelta(days=1)
        windows.append((day, (
            int(datetime.combine(day, opening, store.timezone).timestamp()),
            int(datetime.combine(last, closing, store.timezone).timestamp()),
        )))
    return windows


def _inside(rows: list[dict[str, Any]], key: str, window: Window) -> list[dict[str, Any]]:
    """Righe del periodo, da un elenco gia' in ordine di tempo."""
    first, last = (bisect_left(rows, ts, key=lambda row: row[key]) for ts in window)
    return rows[first:last]


def _totals(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "times": len(events),
        "seconds": sum(e["end_ts"] - e["start_ts"] for e in events),
        "peak": max((e["max_a"] for e in events), default=None),
        "count": sum(e["count"] or 0 for e in events),
    }


def build_report(
    store: Store,
    sounds: list[dict[str, Any]],
    start: date,
    end: date,
    hours: tuple[time, time] | None = None,
    sound: str = "",
    language: str = "it",
) -> Report:
    windows = day_windows(store, start, end, hours)
    spans = [span for _, span in windows]
    known = {s["name"]: s for s in sounds}
    labels = italian_labels() if language == "it" else {}

    def localized(name: str, key: str) -> str:
        data = known.get(name, {})
        return (language == "en" and data.get(f"{key}_en")) or data.get(key) or ""

    def shown(name: str) -> str:
        return localized(name, "name") or name

    events = [e for e in store.events(spans) if not sound or e["category"] == sound]
    for event in events:
        event["name"] = shown(event["category"])
        event["unit"] = localized(event["category"], "count_as") if event["count"] else ""
        if event["unit"]:
            event["note"] = event["unit"]
        else:
            other = event["category"] == OTHER
            event["note"] = labels.get(event["detail"], event["detail"]) if other else ""
            event["count"] = None
    levels = store.levels_10m(spans)

    # Nell'ordine dei moduli; in coda i suoni di moduli poi rimossi.
    found = dict.fromkeys(e["category"] for e in events)
    names = [name for name in known if name in found] + [n for n in found if n not in known]
    by_sound = []
    for name in names:
        own = [e for e in events if e["category"] == name]
        by_sound.append({"name": shown(name), "unit": localized(name, "count_as"),
                         "events": own, **_totals(own)})

    by_day = []
    for day, window in windows:
        own = _inside(events, "start_ts", window)
        points = _inside(levels, "ts_utc", window)
        by_day.append({
            "date": day, "window": window, "events": own, **_totals(own),
            "leq_a": energy_average([p["leq_a"] for p in points], [p["n"] for p in points])
            if points else None,
            "max_a": max((p["max_a"] for p in points), default=None),
        })

    return Report(
        text=TEXTS[language], language=language, windows=windows, hours=hours,
        sound=shown(sound) if sound else "", created=datetime.now(store.timezone),
        events=events, levels=levels, stats=store.stats(spans), sounds=by_sound, days=by_day,
    )


def csv_report(report: Report) -> bytes:
    """Elenco dei rumori; in italiano con ; e virgola decimale, come lo apre Excel."""
    t = report.text
    italian = report.language == "it"

    def number(value: float) -> str:
        return f"{value:.1f}".replace(".", "," if italian else ".")

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";" if italian else ",")
    writer.writerow([t["start"], t["end"], t["sound"], f"{t['duration']} (s)", t["count"],
                     t["detail"], t["peak"], t["background"]])
    for e in report.events:
        writer.writerow([
            *(report.local(e[k]).strftime("%Y-%m-%d %H:%M:%S") for k in ("start_ts", "end_ts")),
            e["name"], e["end_ts"] - e["start_ts"], e["count"] or "", e["note"],
            number(e["max_a"]), number(e["background_a"]),
        ])
    return out.getvalue().encode("utf-8-sig")
