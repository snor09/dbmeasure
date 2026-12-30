# Third-party components

dBMeasure's own code is under the MIT license (`LICENSE`). The repository also includes the
components below, which keep their own licenses:

| Component | Files | License | Authors |
|------------|------|---------|--------|
| [YAMNet](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet) | `src/dbmeasure/models/yamnet.tflite`, `labels.csv` | [Apache 2.0](licenses/Apache-2.0.txt) | Google LLC, The TensorFlow Authors |
| [AudioSet](https://research.google.com/audioset/) (sound names) | `labels.csv`; `labels_it.txt` is an Italian translation made for this project | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Google LLC |
| [Chart.js](https://www.chartjs.org) 4.4.1 | `src/dbmeasure/static/chart.umd.min.js` | [MIT](licenses/Chart.js.txt) | Chart.js Contributors |
| [@kurkle/color](https://github.com/kurkle/color) | bundled in Chart.js | [MIT](licenses/kurkle-color.txt) | Jukka Kurkela |
| [Lucide](https://lucide.dev) | drawings in `src/dbmeasure/static/icons.js` | [ISC, partly MIT](licenses/Lucide.txt) | Lucide Icons and Contributors, Cole Bemis |
| [Host Grotesk](https://github.com/Element-Type/HostGrotesk) | `src/dbmeasure/static/fonts/` | [OFL 1.1](src/dbmeasure/static/fonts/OFL.txt) | The Host Grotesk Project Authors |
| [Atkinson Hyperlegible Mono](https://github.com/googlefonts/atkinson-hyperlegible-next-mono) | `src/dbmeasure/static/fonts/` | [OFL 1.1](src/dbmeasure/static/fonts/OFL.txt) | The Atkinson Hyperlegible Mono Project Authors |

The Python libraries in `requirements.txt` are not included: `pip` downloads them, each under its own
license.
