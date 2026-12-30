"""Verifiche strutturali della dashboard: regressione del resize infinito.

Il bug era causato da Chart.js responsive senza un contenitore ad altezza
fissa: il canvas cresceva a ogni aggiornamento trascinando l'altezza della
pagina all'infinito. Questi test bloccano quella configurazione.
"""

from __future__ import annotations

import re

from dbmeasure.api import STATIC_DIR
from dbmeasure.sounds import OTHER_ICON, load_sounds

INDEX = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
STYLE = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
APP = (STATIC_DIR / "app.js").read_text(encoding="utf-8")


def test_canvas_is_inside_fixed_height_container():
    assert re.search(
        r'<div class="chart-container">\s*<canvas id="chart"[^>]*></canvas>\s*</div>',
        INDEX,
    ), "il canvas deve stare in .chart-container senza attributi di altezza"


def test_canvas_has_no_height_attribute():
    tag = re.search(r"<canvas[^>]*>", INDEX)
    assert tag is not None
    assert "height" not in tag.group(0), "l'attributo height innesca il feedback loop"


def test_container_has_fixed_height():
    rule = re.search(
        r"\.chart-container\s*\{([^}]*)\}", STYLE
    )
    assert rule is not None, "manca la regola .chart-container"
    declarations = rule.group(1)
    assert re.search(r"height:\s*\d+px", declarations), "altezza fissa richiesta"
    assert re.search(r"position:\s*relative", declarations) is not None


def test_chart_uses_fixed_aspect_ratio_mode():
    assert "responsive: true" in APP
    assert "maintainAspectRatio: false" in APP


def test_range_is_already_in_seconds():
    assert "* 3600" not in APP


def test_script_ids_exist_in_page():
    ids = set(re.findall(r'el\("([\w-]+)"\)|setText\("([\w-]+)"', APP))
    for pair in ids:
        assert f'id="{pair[0] or pair[1]}"' in INDEX


def test_every_text_exists_in_every_language():
    source = (STATIC_DIR / "i18n.js").read_text(encoding="utf-8")
    _, italian, english = re.split(r"^  (?:it|en): \{$", source, flags=re.M)
    english = english.split("\n};")[0]
    keys = [set(re.findall(r"(?:^ {4}|, )(\w+): ", text, flags=re.M)) for text in (italian, english)]
    assert keys[0] == keys[1]
    used = set(re.findall(r'data-i18n="(\w+)"', INDEX)) | set(re.findall(r"\bT\.(\w+)", APP))
    assert used <= keys[0]
    for code in re.findall(r'<option value="(\w\w)">', INDEX):
        assert f"\n  {code}: {{" in source


def test_included_modules_use_drawn_icons():
    source = (STATIC_DIR / "icons.js").read_text(encoding="utf-8")
    for icon in [OTHER_ICON, *(sound.icon for sound in load_sounds())]:
        assert f'"{icon}": ' in source


def test_page_works_without_internet():
    for name in ("index.html", "app.js", "style.css", "base.css", "report.css"):
        assert "https://" not in (STATIC_DIR / name).read_text(encoding="utf-8"), name
