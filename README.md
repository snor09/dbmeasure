# dBMeasure

**Cosa fa rumore in casa, quando e quanto.** dBMeasure ascolta una stanza con un comune microfono,
riconosce i suoni (cane, chitarra, musica, voci, elettrodomestici, porte) e li mostra in una
dashboard locale, in italiano o in inglese.

*Home noise monitor: it measures the sound level, recognises what is making noise and shows it
in a local dashboard (Italian and English). No audio is ever stored or sent anywhere.*

![La dashboard con dati di esempio](docs/dashboard.png)

- **Privato**: l'audio non viene salvato ne' inviato. Si registrano solo livelli ed eventi, in un
  file sul proprio computer. Dopo l'installazione funziona senza internet.
- **Modulare**: ogni suono e' un piccolo file di testo. Per riconoscerne uno nuovo basta aggiungerlo.
- **Esportabile**: Excel, CSV o report da stampare, per giorno, periodo o fascia oraria.

> Le misure sono **indicative**: servono a capire quanto rumore c'e', non sostituiscono un
> fonometro certificato ne' una perizia.

## Che cosa serve

- Python 3.11 o successivo su Windows o Linux, a 64 bit. Basta un computer piccolo, anche una
  scheda ARM.
- Un microfono visto dal sistema: vanno bene quelli USB economici e quelli integrati. Se
  possibile, disattivare la regolazione automatica del volume (AGC), che altera i livelli.

## Installazione

Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m dbmeasure devices
```

Linux (serve PortAudio, su Debian e Ubuntu `sudo apt install libportaudio2 python3-venv`):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export PYTHONPATH=src
.venv/bin/python -m dbmeasure devices
```

`devices` elenca i microfoni trovati.

## Uso

Servono due programmi, in due finestre del terminale (in entrambe va impostato `PYTHONPATH`).
Da qui in poi `python` e' quello dentro `.venv`:

```
python -m dbmeasure capture          # ascolta e registra
python -m dbmeasure serve --purge    # dashboard, e pulizia giornaliera dei dati vecchi
```

Aprire `http://127.0.0.1:8000/`. Ctrl+C per fermare.

Per provare senza microfono: `capture --simulate --blocks 60` registra un minuto di segnale di
prova, `capture --file prova.wav` ascolta una registrazione.

## Aggiungere un suono

Ogni suono e' un file in `src/dbmeasure/sounds/`. Per esempio `gatto.yaml`:

```yaml
name: Gatto
icon: cat
labels: [Gatto, Miagolio]  # etichette del modello, in italiano o in inglese
min_score: 0.2          # sicurezza richiesta, da 0 a 1
```

Poi riavviare i due programmi. Il modello conosce 521 suoni: `python -m dbmeasure sounds gatto`
cerca le etichette, e la colonna *Dettaglio* degli eventi "Altro" mostra quella da usare. `icon` e'
il nome di un disegno in `src/dbmeasure/static/icons.js` oppure un'emoji.

| Chiave facoltativa | Significato | Predefinito |
|--------------------|-------------|-------------|
| `average_seconds` | media del punteggio su piu' secondi, per i suoni continui | 1 |
| `min_seconds` | secondi necessari per registrare l'evento | 1 |
| `gap_seconds` | pausa che separa due eventi | 30 |
| `count_as` | conta i colpi brevi e li chiama cosi' (es. `abbai`) | |
| `hidden_by` | nome del suono che lo copre (la chitarra copre la musica) | |
| `name_en`, `count_as_en` | testi per la dashboard in inglese | |
| `enabled` | `false` per spegnerlo senza cancellare il file | true |

Un file sbagliato viene saltato e segnalato nel log.

## Esportare i dati

Il tasto **Esporta** prepara un giorno o piu' giorni (fino a 366), anche solo per una fascia oraria
(es. 22:00-07:00, contata nel giorno in cui inizia) o per un solo suono:

- **Excel**: riepilogo, giorni, rumori e livelli ogni 10 minuti, con grafici;
- **Report**: pagina da stampare o salvare in PDF dal browser;
- **CSV**: solo l'elenco dei rumori.

![Il report delle notti, con dati di esempio](docs/report.png)

## Configurazione

Senza configurazione valgono i valori predefiniti. Per cambiarli copiare `config.example.yaml` in
`config.yaml`: ogni voce e' commentata.

| Problema | Rimedio |
|----------|---------|
| Microfono sbagliato | in `audio.device` scrivere parte del nome mostrato da `devices` |
| Livelli sempre troppo alti o bassi | confrontare con un fonometro e correggere `calibration.offset_db` |
| Suoni lontani o deboli ignorati | abbassare `detection.gate_db` (es. 4) o avvicinare il microfono |
| Un suono scatta per sbaglio | alzare `min_score` nel suo file |
| Un suono non viene riconosciuto | abbassare `min_score` nel suo file |
| Troppi eventi "Altro" | alzare `detection.loud_db`, oppure `other: false` |
| Eventi troppo spezzettati | alzare `gap_seconds` nel file del suono |

I dati stanno in `measurements.db`: il dettaglio al secondo per 15 giorni, i livelli ogni 10 minuti
e gli eventi per 12 mesi. `python -m dbmeasure purge --dry-run` mostra che cosa verrebbe cancellato.

La dashboard risponde solo sul computer dove gira. Per aprirla da altri dispositivi impostare
`web.host: 0.0.0.0`. **Non c'e' password**: usarla solo in una rete di cui ci si fida, mai esposta
su internet.

## Limiti noti

- Senza taratura i dBA possono scostarsi di diversi decibel da quelli reali.
- Il riconoscimento puo' sbagliare: un cane in TV vale come un cane, una canzone per sola chitarra
  come chitarra. La chitarra elettrica distorta puo' risultare "Musica".
- Registrare suoni in ambienti frequentati da altre persone puo' avere implicazioni legali, anche
  se l'audio non viene conservato: informare chi e' presente.

## API

| Endpoint | Descrizione |
|----------|-------------|
| `GET /health` | Controllo leggero (`status`, `version`, `time_utc`) |
| `GET /api/status` | Stato, configurazione, ultimo campione, suoni in corso |
| `GET /api/levels?start=&end=&resolution=1s\|10m&max_points=` | Livelli nel tempo |
| `GET /api/events?date=YYYY-MM-DD` | Rumori del giorno |
| `GET /api/stats/day?date=YYYY-MM-DD` | Leq, minimo, massimo, L10, L50, L90 |
| `GET /api/labels` | Etichette del modello con traduzione italiana |
| `GET /api/stream` | Livello in tempo reale (SSE) |
| `GET /export/{xlsx\|csv\|html}?start=&end=&from=&to=&sound=&lang=it\|en` | Esportazione |

## Sviluppo

```
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

I test non richiedono un microfono.

```
src/dbmeasure/
  audio.py     # microfono, segnale di prova, file WAV
  dsp.py       # ponderazione A, Leq, minimo e massimo
  classify.py  # riconoscimento dei suoni (YAMNet)
  sounds/      # un file per ogni suono
  detect.py    # dai punteggi secondo per secondo agli eventi
  capture.py   # ciclo di registrazione
  storage.py   # SQLite, aggregazione e pulizia
  report*.py   # esportazione
  api.py       # server web
  static/      # dashboard, senza dipendenze esterne
```

## Licenza

[MIT](LICENSE). Modello, caratteri, icone e Chart.js hanno le proprie licenze, elencate in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
