# Componenti di terze parti

Il codice di dBMeasure ha licenza MIT (`LICENSE`). Il repository include anche questi componenti,
che mantengono la propria licenza:

| Componente | File | Licenza | Autori |
|------------|------|---------|--------|
| [YAMNet](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet) | `src/dbmeasure/models/yamnet.tflite`, `labels.csv` | [Apache 2.0](licenses/Apache-2.0.txt) | Google LLC, The TensorFlow Authors |
| [AudioSet](https://research.google.com/audioset/) (nomi dei suoni) | `labels.csv`; `labels_it.txt` ne e' la traduzione italiana, fatta per questo progetto | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Google LLC |
| [Chart.js](https://www.chartjs.org) 4.4.1 | `src/dbmeasure/static/chart.umd.min.js` | [MIT](licenses/Chart.js.txt) | Chart.js Contributors |
| [@kurkle/color](https://github.com/kurkle/color) | incluso in Chart.js | [MIT](licenses/kurkle-color.txt) | Jukka Kurkela |
| [Lucide](https://lucide.dev) | disegni in `src/dbmeasure/static/icons.js` | [ISC, in parte MIT](licenses/Lucide.txt) | Lucide Icons and Contributors, Cole Bemis |
| [Host Grotesk](https://github.com/Element-Type/HostGrotesk) | `src/dbmeasure/static/fonts/` | [OFL 1.1](src/dbmeasure/static/fonts/OFL.txt) | The Host Grotesk Project Authors |
| [Atkinson Hyperlegible Mono](https://github.com/googlefonts/atkinson-hyperlegible-next-mono) | `src/dbmeasure/static/fonts/` | [OFL 1.1](src/dbmeasure/static/fonts/OFL.txt) | The Atkinson Hyperlegible Mono Project Authors |

Le librerie Python di `requirements.txt` non sono incluse: le scarica `pip`, ognuna con la sua
licenza.
