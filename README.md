# dBMeasure

**What is making noise at home, when, and how loud.** dBMeasure listens to a room through an
ordinary microphone, recognises the sounds (dog, guitar, music, voices, appliances, doors) and
shows them in a local dashboard, in English or Italian.

![The dashboard, with sample data](docs/dashboard.png)

- **Private**: audio is never stored or sent anywhere. Only levels and events are saved, in a file
  on your own computer. Once installed, it works without an internet connection.
- **Modular**: each sound is a small text file. Add a file to recognise a new one.
- **Exportable**: Excel, CSV or a printable report, by day, period or time of day.

> Readings are **approximate**. They tell you how noisy a place is, but they do not replace a
> certified sound level meter or an official survey.

## Requirements

- Python 3.11 or later on 64-bit Windows or Linux. A small computer is enough, including ARM boards.
- Any microphone your system can see: inexpensive USB ones and built-in ones both work. Turn off
  automatic gain control (AGC) if you can, because it alters the levels.

## Installation

Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m dbmeasure devices
```

Linux (needs PortAudio; on Debian and Ubuntu `sudo apt install libportaudio2 python3-venv`):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export PYTHONPATH=src
.venv/bin/python -m dbmeasure devices
```

`devices` lists the microphones it found.

## Usage

Run two programs in two terminal windows, with `PYTHONPATH` set in both. From here on, `python` is
the one inside `.venv`:

```
python -m dbmeasure capture          # listen and record levels and events
python -m dbmeasure serve --purge    # dashboard, plus daily clean-up of old data
```

Open `http://127.0.0.1:8000/`. The dashboard opens in the language of your browser, English or
Italian (English for any other). You can change it from the menu at the top right. Press Ctrl+C to
stop.

To try it without a microphone, `capture --simulate --blocks 60` records one minute of a test
signal, and `capture --file sample.wav` listens to a recording.

## Adding a sound

Each sound is a file in `src/dbmeasure/sounds/`. For example, `cat.yaml`:

```yaml
name: Cat
icon: cat
labels: [Cat, Meow]     # labels of the model, in English or Italian
min_score: 0.2          # required confidence, from 0 to 1
```

Then restart both programs. The model knows 521 sounds: `python -m dbmeasure sounds meow` searches
the labels, and the *Detail* column of "Other" events shows which one to use. `icon` is the name of
a drawing in `src/dbmeasure/static/icons.js`, or an emoji.

| Optional key | Meaning | Default |
|--------------|---------|---------|
| `average_seconds` | average the score over several seconds, for continuous sounds | 1 |
| `min_seconds` | seconds needed to record an event | 1 |
| `gap_seconds` | pause that separates two events | 30 |
| `count_as` | count the short bursts and give them this name (e.g. `barks`) | |
| `hidden_by` | name of a sound that covers this one (guitar covers music) | |
| `name_en`, `count_as_en` | texts for the English dashboard, if the others are in Italian | |
| `enabled` | `false` turns the sound off without deleting the file | true |

A file with mistakes is skipped and reported in the log.

## Exporting data

The **Export** button covers one day or several (up to 366), optionally limited to a time of day
(e.g. 22:00 to 07:00, counted on the day it starts) or to a single sound:

- **Excel**: summary, days, sounds and 10-minute levels, with charts;
- **Report**: a page to print or save as PDF from the browser;
- **CSV**: only the list of sounds.

![Night report, with sample data](docs/report.png)

## Configuration

The defaults work without a configuration file. To change them, copy `config.example.yaml` to
`config.yaml` and edit it.

| Problem | Solution |
|---------|----------|
| Wrong microphone | set `audio.device` to part of the name shown by `devices` |
| Levels always too high or too low | compare with a sound level meter and adjust `calibration.offset_db` |
| Distant or quiet sounds are missed | lower `detection.gate_db` (e.g. 4) or move the microphone closer |
| A sound is reported by mistake | raise `min_score` in its file |
| A sound is not recognised | lower `min_score` in its file |
| Too many "Other" events | raise `detection.loud_db`, or set `other: false` |
| Events are split too much | raise `gap_seconds` in the sound's file |

Data is kept in `measurements.db`: per-second detail for 15 days, 10-minute levels and events for
12 months. `python -m dbmeasure purge --dry-run` shows what would be deleted.

The dashboard only answers on the computer it runs on. To open it from other devices, set
`web.host: 0.0.0.0`. **There is no password**: use it only on a network you trust and never expose
it to the internet.

## Known limits

- Without calibration, readings can be several decibels off.
- Recognition can be wrong: a dog on TV counts as a dog, and a song for solo guitar as a guitar.
  Distorted electric guitar may be reported as "Music".
- Monitoring sound where other people live or work may have legal implications, even though no audio
  is kept. Let them know.
- Command line output, logs and code comments are in Italian.

## API

| Endpoint | Description |
|----------|-------------|
| `GET /health` | Lightweight check (`status`, `version`, `time_utc`) |
| `GET /api/status` | Status, configuration, latest sample, sounds heard now |
| `GET /api/levels?start=&end=&resolution=1s\|10m&max_points=` | Levels over time |
| `GET /api/events?date=YYYY-MM-DD` | Sounds of a day |
| `GET /api/stats/day?date=YYYY-MM-DD` | Leq, minimum, maximum, L10, L50, L90 |
| `GET /api/labels` | Labels of the model with their Italian translation |
| `GET /api/stream` | Live level (SSE) |
| `GET /export/{xlsx\|csv\|html}?start=&end=&from=&to=&sound=&lang=it\|en` | Export |

## Development

```
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The tests do not need a microphone.

```
src/dbmeasure/
  audio.py     # microphone, test signal, WAV files
  dsp.py       # A-weighting, Leq, minimum and maximum
  classify.py  # sound recognition (YAMNet)
  sounds/      # one file per sound
  detect.py    # from per-second scores to events
  capture.py   # recording loop
  storage.py   # SQLite, aggregation and clean-up
  report*.py   # export
  api.py       # web server
  static/      # dashboard, no external dependencies
```

## License

[MIT](LICENSE). The model, fonts, icons and Chart.js have their own licenses, listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
