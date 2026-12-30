"""Esportazione in Excel: riepilogo, giorni, rumori e livelli, con grafici."""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

import xlsxwriter

from .report import Report

LEVEL = "#1F6FB2"
PEAK = "#A9CBE8"
EVENT = "#D98E04"
# Oltre questi giorni il grafico ogni 10 minuti non si legge: un punto al giorno.
CHART_DAYS = 14


def xlsx_report(report: Report) -> bytes:
    t = report.text
    out = io.BytesIO()
    book = xlsxwriter.Workbook(out, {"in_memory": True, "strings_to_formulas": False})
    book.formats[0].set_font_name("Arial")
    book.formats[0].set_font_size(10)

    def style(**options: Any):
        return book.add_format({"font_name": "Arial", "font_size": 10, **options})

    title = style(bold=True, font_size=16)
    heading = style(bold=True, font_size=12)
    header = style(bold=True, bottom=1, bg_color="#EEF1F4", text_wrap=True, valign="vcenter")
    header_right = style(bold=True, bottom=1, bg_color="#EEF1F4", text_wrap=True,
                         valign="vcenter", align="right")
    text, muted = style(), style(font_color="#5B6570")
    note = style(font_color="#5B6570", text_wrap=True, valign="top")
    level, whole = style(num_format="0.0"), style(num_format="0")
    # Sotto le 24 ore Excel mostrerebbe le ore come orario: [h] le conta.
    duration = style(num_format="[h]:mm:ss")
    day = style(num_format=t["xlsx_date"], align="left")
    moment = style(num_format=f"{t['xlsx_date']} hh:mm:ss", align="left")
    minute = style(num_format=f"{t['xlsx_date']} hh:mm", align="left")
    total = {"bold": True, "top": 1}
    total_text, total_whole = style(**total), style(**total, num_format="0")
    total_level, total_duration = (
        style(**total, num_format="0.0"), style(**total, num_format="[h]:mm:ss"))

    summary = book.add_worksheet(t["summary"])
    several = len(report.days) > 1
    days = book.add_worksheet(t["days"]) if several else None
    events = book.add_worksheet(t["events"])
    levels = book.add_worksheet(t["levels"])
    for sheet in filter(None, (summary, days, events, levels)):
        sheet.hide_gridlines(2)
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)

    def local(ts: int) -> datetime:
        return report.local(ts).replace(tzinfo=None)

    def headers(sheet, row: int, names: list[str], left: int) -> None:
        for column, name in enumerate(names):
            sheet.write_string(row, column, name, header if column < left else header_right)

    def number(sheet, row: int, column: int, value: float | None, fmt) -> None:
        if value is None:
            sheet.write_blank(row, column, None, fmt)
        else:
            sheet.write_number(row, column, value, fmt)

    # Rumori
    headers(events, 0, [t["start"], t["end"], t["sound"], t["detail"], t["count"],
                        t["duration"], t["peak"], t["background"]], 4)
    for row, e in enumerate(report.events, 1):
        events.write_datetime(row, 0, local(e["start_ts"]), moment)
        events.write_datetime(row, 1, local(e["end_ts"]), moment)
        events.write_string(row, 2, e["name"], text)
        events.write_string(row, 3, e["note"], text)
        number(events, row, 4, e["count"], whole)
        # Dal conteggio dei secondi: con l'ora legale Fine - Inizio puo' sbagliare di un'ora.
        events.write_number(row, 5, (e["end_ts"] - e["start_ts"]) / 86400, duration)
        events.write_number(row, 6, e["max_a"], level)
        events.write_number(row, 7, e["background_a"], level)
    if report.events:
        events.autofilter(0, 0, len(report.events), 7)
    else:
        events.write_string(1, 0, t["no_events"], muted)
    events.set_column(0, 1, 20)
    events.set_column(2, 3, 20)
    events.set_column(4, 7, 13)
    events.freeze_panes(1, 0)
    events.repeat_rows(0)

    # Livelli; una riga vuota separa le fasce, cosi' il grafico non le unisce.
    headers(levels, 0, [t["time"], t["average"], t["peak"], t["minimum"]], 1)
    row = 0
    previous = None
    for p in report.levels:
        if previous is not None and p["ts_utc"] - previous > 1200:
            row += 1
        previous = p["ts_utc"]
        row += 1
        levels.write_datetime(row, 0, local(p["ts_utc"]), minute)
        for column, key in enumerate(("leq_a", "max_a", "min_a"), 1):
            levels.write_number(row, column, round(p[key], 1), level)
    last_level = row
    if not report.levels:
        levels.write_string(1, 0, t["no_levels"], muted)
    levels.set_column(0, 0, 20)
    levels.set_column(1, 3, 16)
    levels.freeze_panes(1, 0)
    levels.repeat_rows(0)

    # Formule sul foglio Rumori: restano giuste se si toglie o corregge una riga.
    last = max(len(report.events), 1) + 1

    def column(letter: str) -> str:
        return f"'{t['events']}'!${letter}$2:${letter}${last}"

    def totals(sheet, row: int, first: int, rule: str, data: dict[str, Any]) -> None:
        sheet.write_formula(row, first, f"=COUNTIFS({rule})", whole, data["times"])
        sheet.write_formula(row, first + 1, f"=SUMIFS({column('F')},{rule})", duration,
                            data["seconds"] / 86400)
        peak = f"_xlfn.MAXIFS({column('G')},{rule})"
        sheet.write_formula(row, first + 2, f'=IF(COUNTIFS({rule})=0,"",{peak})', level,
                            "" if data["peak"] is None else data["peak"])
        sheet.write_formula(row, first + 3, f"=SUMIFS({column('E')},{rule})", whole, data["count"])

    # Per giorno
    if days:
        headers(days, 0, [t["night"] if report.overnight else t["day"], t["times"], t["total"],
                          t["peak"], t["count"], t["average"], t["maximum"]], 1)
        for row, (data, (_, window)) in enumerate(zip(report.days, report.windows), 1):
            days.write_datetime(row, 0, datetime.combine(data["date"], datetime.min.time()), day)
            starts = column("A")
            hours = (report.hours or (datetime.min.time(),))[0]
            opening = f"$A{row + 1}+TIME({hours.hour},{hours.minute},0)"
            length = local(window[1]) - local(window[0])
            closing = f"{opening}+{int(length.total_seconds() // 60)}/1440"
            # Mezzo secondo di margine: le date di Excel sono numeri con la virgola.
            half = "0.5/86400"
            rule = f'{starts},">="&({opening}-{half}),{starts},"<"&({closing}-{half})'
            totals(days, row, 1, rule, data)
            number(days, row, 5, data["leq_a"], level)
            number(days, row, 6, data["max_a"], level)
        days.set_column(0, 0, 16)
        days.set_column(1, 6, 15)
        days.freeze_panes(1, 0)
        days.repeat_rows(0)

    # Riepilogo
    summary.set_column(0, 0, 24)
    summary.set_column(1, 4, 16)
    summary.write_string(0, 0, t["title"], title)
    summary.set_row(0, 26)
    facts = [
        (t["period"], report.period_text), (t["hours"], report.hours_text),
        (t["sound"], report.sound or t["all"]),
        (t["created"], report.created.strftime(f"{t['date_format']} %H:%M")),
    ]
    for row, (name, value) in enumerate(facts, 1):
        summary.write_string(row, 0, name, muted)
        summary.write_string(row, 1, value, text)
    summary.merge_range(5, 0, 5, 4, t["note"], note)
    summary.set_row(5, 54)

    summary.write_string(7, 0, t["by_sound"], heading)
    headers(summary, 8, [t["sound"], t["times"], t["total"], t["peak"], t["count"]], 1)
    row = 8
    for row, data in enumerate(report.sounds, 9):
        summary.write_string(row, 0, data["name"], text)
        totals(summary, row, 1, f"{column('C')},$A{row + 1}", data)
    if report.sounds:
        first, end = 10, row + 1
        row += 1
        summary.write_string(row, 0, t["sum"], total_text)
        for index, (function, fmt, value) in enumerate((
            ("SUM", total_whole, len(report.events)),
            ("SUM", total_duration, sum(d["seconds"] for d in report.sounds) / 86400),
            ("MAX", total_level, max(d["peak"] for d in report.sounds)),
            ("SUM", total_whole, sum(d["count"] for d in report.sounds)),
        ), 1):
            letter = "ABCDE"[index]
            summary.write_formula(row, index, f"={function}({letter}{first}:{letter}{end})",
                                  fmt, value)
    else:
        row += 1
        summary.write_string(row, 0, t["no_events"], muted)

    row += 2
    summary.write_string(row, 0, f"{t['stats']} (dBA)", heading)
    for key, name, meaning in (
        ("leq_a", "Leq", t["average_short"]), ("max_a", "Max", ""), ("min_a", "Min", ""),
        ("l10", "L10", t["L10"]), ("l50", "L50", t["L50"]), ("l90", "L90", t["L90"]),
    ):
        row += 1
        summary.write_string(row, 0, name, text)
        number(summary, row, 1, report.stats[key], level)
        summary.write_string(row, 2, meaning, muted)

    def level_chart(sheet, end: int, columns: tuple[int, int], date_format: str, name: str):
        chart = book.add_chart({"type": "line"})
        for column_index, colour, label in (
            (columns[1], PEAK, t["peak_short"]), (columns[0], LEVEL, t["average_short"])
        ):
            chart.add_series({
                "name": label,
                "categories": [sheet.name, 1, 0, end, 0],
                "values": [sheet.name, 1, column_index, end, column_index],
                "line": {"color": colour, "width": 1.5},
            })
        font = {"name": "Arial", "size": 9, "color": "#5B6570"}
        chart.set_title({"name": name, "overlay": False,
                         "name_font": {"name": "Arial", "size": 12}})
        chart.set_x_axis({"text_axis": True, "num_format": date_format, "num_font": font,
                          "interval_unit": max(1, end // 8), "interval_tick": max(1, end // 8),
                          "label_position": "low"})
        lows = [p["leq_a"] for p in report.levels]
        chart.set_y_axis({"name": "dBA", "name_font": font, "num_font": font, "num_format": "0",
                          "min": int(min(lows) // 10 * 10),
                          "major_gridlines": {"visible": True, "line": {"color": "#E3E7EB"}}})
        chart.set_legend({"position": "bottom", "font": font})
        chart.show_blanks_as("gap")
        chart.set_size({"width": 720, "height": 300})
        return chart

    row += 2
    if report.levels:
        if days and len(report.days) > CHART_DAYS:
            chart = level_chart(days, len(report.days), (5, 6), "dd/mm", t["level_day"])
        else:
            chart = level_chart(levels, last_level, (1, 2), "dd/mm hh:mm" if several else "hh:mm",
                                t["level_10m"])
        summary.insert_chart(row, 0, chart)
        row += 16
    if report.sounds:
        chart = book.add_chart({"type": "bar"})
        chart.add_series({
            "name": t["total"], "categories": [summary.name, 9, 0, 8 + len(report.sounds), 0],
            "values": [summary.name, 9, 2, 8 + len(report.sounds), 2],
            "fill": {"color": EVENT}, "gap": 60, "data_labels": {"value": True},
        })
        chart.set_title({"name": t["total"], "overlay": False,
                         "name_font": {"name": "Arial", "size": 12}})
        chart.set_legend({"none": True})
        chart.set_x_axis({"visible": False, "major_gridlines": {"visible": False}})
        chart.set_y_axis({"reverse": True, "num_font": {"name": "Arial", "size": 9}})
        chart.set_size({"width": 720, "height": 90 + 32 * len(report.sounds)})
        summary.insert_chart(row, 0, chart)

    book.close()
    return out.getvalue()
