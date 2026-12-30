"""Report da leggere, stampare o salvare in PDF dal browser."""

from __future__ import annotations

from html import escape
from typing import Any

from .report import Report
from .report_xlsx import CHART_DAYS
from .storage import Window

# Oltre, l'elenco occuperebbe decine di pagine.
MAX_LISTED = 300

WIDTH, HEIGHT = 720, 210
LEFT, RIGHT, TOP, BOTTOM = 34, 4, 8, 22


def _duration(seconds: int) -> str:
    minutes, rest = divmod(seconds, 60)
    if minutes == 0:
        return f"{seconds} s"
    if minutes < 60:
        return f"{minutes} min {rest} s" if rest else f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60} min"


def _level(value: float | None) -> str:
    return "--" if value is None else f"{value:.1f}"


def _ticks(report: Report, window: Window) -> list[tuple[float, str]]:
    """Ore tonde del periodo, con la posizione da 0 a 100."""
    start, end = window
    hours = (end - start) / 3600
    step = 3 if hours > 12 else 2 if hours > 6 else 1
    moment = report.local(start).replace(minute=0, second=0)
    ticks = []
    ts = int(moment.timestamp())
    while ts <= end:
        hour = report.local(ts).hour
        if ts >= start and hour % step == 0:
            ticks.append(((ts - start) / (end - start) * 100, f"{hour:02d}"))
        ts += 3600
    return ticks


def _hours(report: Report, window: Window) -> str:
    return '<span class="hours" aria-hidden="true">' + "".join(
        f'<span style="left:{x:.2f}%">{hour}</span>' for x, hour in _ticks(report, window)
    ) + "</span>"


def _lane(report: Report, window: Window, events: list[dict[str, Any]]) -> str:
    start, end = window
    scale = 100 / (end - start)
    marks = "".join(f'<i style="left:{x:.2f}%"></i>' for x, _ in _ticks(report, window))
    bars = "".join(
        f'<b style="left:{(e["start_ts"] - start) * scale:.3f}%;'
        f'width:{(min(e["end_ts"], end) - e["start_ts"]) * scale:.3f}%"></b>'
        for e in events
    )
    return f'<div class="lane">{marks}{bars}</div>'


def _chart(report: Report) -> str:
    """Livello medio e picco; le fasce orarie stanno una accanto all'altra."""
    daily = len(report.days) > CHART_DAYS
    points: list[tuple[float, float, float] | None] = []
    labels: list[tuple[float, str]] = []
    if daily:
        total = float(len(report.days))
        every = max(1, len(report.days) // 10)
        for index, d in enumerate(report.days):
            points.append(None if d["leq_a"] is None else (index + 0.5, d["leq_a"], d["max_a"]))
            if index % every == 0:
                labels.append((index + 0.5, d["date"].strftime("%d/%m")))
    else:
        total = 0.0
        levels = iter(report.levels)
        point = next(levels, None)
        for day, window in report.windows:
            start, end = window
            if len(report.windows) == 1:
                labels = [(x / 100 * (end - start), f"{hour}:00")
                          for x, hour in _ticks(report, window)]
            else:
                labels.append((total + (end - start) / 2, day.strftime("%d/%m")))
            points.append(None)
            previous = None
            while point and point["ts_utc"] < end:
                if previous is not None and point["ts_utc"] - previous > 1200:
                    points.append(None)
                previous = point["ts_utc"]
                points.append((total + previous - start, point["leq_a"], point["max_a"]))
                point = next(levels, None)
            total += end - start

    known = [p for p in points if p]
    low = min(p[1] for p in known) // 10 * 10
    high = max(max(p[2] for p in known) // 10 * 10 + 10, low + 20)

    def x(value: float) -> float:
        return LEFT + value / total * (WIDTH - LEFT - RIGHT)

    def y(value: float) -> float:
        return HEIGHT - BOTTOM - (value - low) / (high - low) * (HEIGHT - TOP - BOTTOM)

    runs: list[list[tuple[float, float, float]]] = [[]]
    for p in points:
        if p:
            runs[-1].append(p)
        else:
            runs.append([])
    shapes = []
    for run in filter(None, runs):
        average = [f"{x(a):.1f},{y(b):.1f}" for a, b, _ in run]
        peak = [f"{x(a):.1f},{y(c):.1f}" for a, _, c in run]
        if len(run) == 1:  # un punto isolato: con una linea non si vedrebbe
            shapes.append(f'<path class="range" d="M{average[0]}L{peak[0]}"/>')
            cx, cy = average[0].split(",")
            shapes.append(f'<circle class="dot" cx="{cx}" cy="{cy}" r="2.5"/>')
            continue
        shapes.append(f'<polygon class="band" points="{" ".join(peak + average[::-1])}"/>')
        shapes.append(f'<polyline class="peak" points="{" ".join(peak)}"/>')
        shapes.append(f'<polyline class="average" points="{" ".join(average)}"/>')
    grid = "".join(
        f'<line x1="{LEFT}" x2="{WIDTH - RIGHT}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
        f'<text x="{LEFT - 6}" y="{y(v) + 3.5:.1f}" text-anchor="end">{v}</text>'
        for v in range(int(low), int(high) + 1, 10)
    )
    names = "".join(
        f'<text x="{min(max(x(v), LEFT + 14), WIDTH - 16):.1f}" y="{HEIGHT - 5}" '
        f'text-anchor="middle">{name}</text>'
        for v, name in labels
    )
    t = report.text
    title = t["level_day"] if daily else t["level_10m"]
    return (
        f'<section><h2>{title} <small>dBA</small></h2>'
        f'<p class="legend"><span class="key-average">{t["average_short"]}</span>'
        f'<span class="key-peak">{t["peak_short"]}</span></p>'
        f'<svg class="chart" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{title}">'
        f'{grid}{names}{"".join(shapes)}</svg></section>'
    )


def _table(kind: str, headers: list[tuple[str, str]], rows: list[str]) -> str:
    head = "".join(f'<th class="{c}">{name}</th>' for name, c in headers)
    return (f'<table class="{kind}"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def _row(*cells: tuple[str, str]) -> str:
    return "<tr>" + "".join(f'<td class="{c}">{value}</td>' for value, c in cells) + "</tr>"


def html_report(report: Report) -> str:
    t = report.text
    several = len(report.days) > 1
    # Con piu' giorni le corsie stanno nella tabella dei giorni.
    single = None if several else report.windows[0][1]

    def times(data: dict[str, Any]) -> str:
        if data.get("unit") and data["count"]:
            return f"{data['times']} ({data['count']} {escape(data['unit'])})"
        return str(data["times"])

    parts = []
    if report.sounds:
        headers = [(t["sound"], ""), (t["times"], "n"), (t["total"], "n"), (t["peak"], "n")]
        if single:
            headers.insert(1, (_hours(report, single), "wide"))
        rows = []
        for data in report.sounds:
            cells = [(escape(data["name"]), ""), (times(data), "n"),
                     (_duration(data["seconds"]), "n"), (_level(data["peak"]), "n")]
            if single:
                cells.insert(1, (_lane(report, single, data["events"]), "wide"))
            rows.append(_row(*cells))
        parts.append(f'<section><h2>{t["by_sound"]}</h2>{_table("sounds", headers, rows)}</section>')
    else:
        parts.append(f'<section><h2>{t["by_sound"]}</h2><p>{t["no_events"]}</p></section>')

    if several:
        headers = [
            (t["night"] if report.overnight else t["day"], ""),
            (_hours(report, report.windows[0][1]), "wide"),
            (t["times"], "n"), (t["total"], "n"), (t["peak"], "n"), ("Leq", "n"),
        ]
        rows = [
            _row((d["date"].strftime(t["date_format"]), "n day"),
                 (_lane(report, d["window"], d["events"]), "wide"),
                 (str(d["times"]), "n"), (_duration(d["seconds"]) if d["times"] else "--", "n"),
                 (_level(d["peak"]), "n"), (_level(d["leq_a"]), "n"))
            for d in report.days
        ]
        parts.append(f'<section><h2>{t["days"]}</h2>{_table("days", headers, rows)}</section>')

    if report.levels:
        parts.append(_chart(report))
        stats = "".join(
            f'<div><dt>{name}</dt><dd>{_level(report.stats[key])}</dd>'
            f'<dd class="meaning">{meaning}</dd></div>'
            for key, name, meaning in (
                ("leq_a", "Leq", t["average_short"]), ("min_a", "Min", ""), ("max_a", "Max", ""),
                ("l10", "L10", t["L10"]), ("l50", "L50", t["L50"]), ("l90", "L90", t["L90"]))
        )
        parts.append(f'<section class="keep"><h2>{t["stats"]} <small>dBA</small></h2>'
                     f'<dl class="stats">{stats}</dl></section>')
    else:
        parts.append(f'<section><h2>{t["stats"]}</h2><p>{t["no_levels"]}</p></section>')

    if len(report.events) > MAX_LISTED:
        parts.append(f'<section><h2>{t["event_list"]}</h2>'
                     f'<p>{t["too_many"].format(n=len(report.events))}</p></section>')
    elif report.events:
        dated = several or report.overnight
        when = f"{t['date_format']} %H:%M:%S" if dated else "%H:%M:%S"
        rows = [
            _row((report.local(e["start_ts"]).strftime(when), "n day"), (escape(e["name"]), ""),
                 (escape(f"{e['count'] or ''} {e['note']}".strip()), ""),
                 (_duration(e["end_ts"] - e["start_ts"]), "n"),
                 (_level(e["max_a"]), "n"), (_level(e["background_a"]), "n"))
            for e in report.events
        ]
        headers = [(t["start"], ""), (t["sound"], ""), (t["detail"], ""), (t["duration"], "n"),
                   (t["peak"], "n"), (t["background"], "n")]
        parts.append(f'<section><h2>{t["event_list"]}</h2>{_table("events", headers, rows)}</section>')

    facts = "".join(
        f"<div><dt>{name}</dt><dd>{escape(value)}</dd></div>"
        for name, value in (
            (t["period"], report.period_text), (t["hours"], report.hours_text),
            (t["sound"], report.sound or t["all"]),
            (t["created"], report.created.strftime(f"{t['date_format']} %H:%M")))
    )
    return f"""<!DOCTYPE html>
<html lang="{report.language}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{report.filename}</title>
  <link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
  <link rel="stylesheet" href="/static/report.css">
</head>
<body>
  <header>
    <h1>{t["title"]}</h1>
    <button type="button" onclick="print()">{t["print"]}</button>
    <dl class="facts">{facts}</dl>
  </header>
  <main>{"".join(parts)}</main>
  <footer>{t["note"]}</footer>
</body>
</html>
"""
