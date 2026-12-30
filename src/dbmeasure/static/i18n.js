"use strict";

// Testi della dashboard. Per una nuova lingua: un blocco qui e una voce nel
// menu #language di index.html.
const TEXTS = {
  it: {
    locale: "it-IT",
    subtitle: "Monitoraggio del livello sonoro, dBA indicativi",
    language: "Lingua", currentLevel: "Livello attuale", noData: "nessun dato",
    nowTitle: "Cosa fa rumore adesso", dayTitle: "Rumori del giorno",
    date: "Data", sound: "Suono", all: "Tutti", times: "Volte",
    totalDuration: "Durata totale", peakDba: "Picco (dBA)", lastTime: "Ultima volta",
    when: "Quando", list: "Elenco", time: "Ora", duration: "Durata",
    background: "Fondo", backgroundDba: "Fondo (dBA)", detail: "Dettaglio",
    levelTitle: "Livello sonoro", range: "Intervallo", hour1: "Ultima ora",
    hours6: "Ultime 6 ore", hours24: "Ultime 24 ore", resolution: "Dettaglio",
    maximum: "Massimo", statsTitle: "Statistiche del livello", loading: "Caricamento…",
    averageLevel: "Livello medio", peak: "Picco", source: "Fonte",
    quiet: "Tutto tranquillo", heard: (names) => names,
    stopped: "Acquisizione ferma",
    disabled: "Riconoscimento disattivato",
    updated: (time) => `aggiornato alle ${time}`,
    stoppedSince: (time) => `acquisizione ferma dal ${time}`,
    lost: "Connessione persa, nuovo tentativo in corso…",
    minutes: (n) => `${n} minuti`,
    noEvents: "Nessun rumore registrato in questo giorno.",
    statsHelp: "Cosa significano", helpIntro: "Livelli in dBA di tutta la giornata.",
    helpLeq: "Livello medio. I rumori forti pesano di più, anche se brevi.",
    helpMinMax: "Il momento più silenzioso e quello più rumoroso.",
    helpL10: "Superato solo per il 10% del tempo: i momenti più rumorosi.",
    helpL50: "Superato per metà del tempo: il livello tipico.",
    helpL90: "Superato per il 90% del tempo: il rumore di fondo.",
    export: "Esporta", exportTitle: "Esporta i dati", period: "Periodo",
    fromDay: "Dal giorno", toDay: "Al giorno", todayOnly: "Oggi",
    days7: "Ultimi 7 giorni", days30: "Ultimi 30 giorni",
    hoursTitle: "Fascia oraria", fromHour: "Dalle", toHour: "Alle",
    hoursHint: "Vuota: giornata intera. Vale per ogni giorno, anche oltre la mezzanotte (22:00, 07:00).",
    format: "Formato", aboutXlsx: "riepilogo, elenco, livelli e grafici",
    aboutReport: "da stampare o salvare in PDF", aboutCsv: "solo l'elenco dei rumori",
    cancel: "Annulla", preparing: "Preparazione…",
    wrongDays: "Il giorno finale precede quello iniziale.",
    tooManyDays: "Si possono esportare al massimo 366 giorni.",
    exportFailed: "Esportazione non riuscita. Riprova tra poco.",
    status: (r, mb) => `Archivio di ${r.bucket_months} mesi, ` +
      `dettaglio al secondo per ${r.raw_days} giorni. Database: ${mb} MB.`
  },
  en: {
    locale: "en-GB",
    subtitle: "Sound level monitoring, approximate dBA",
    language: "Language", currentLevel: "Current level", noData: "no data",
    nowTitle: "What is making noise now", dayTitle: "Sounds of the day",
    date: "Date", sound: "Sound", all: "All", times: "Times",
    totalDuration: "Total duration", peakDba: "Peak (dBA)", lastTime: "Last time",
    when: "When", list: "List", time: "Time", duration: "Duration",
    background: "Background", backgroundDba: "Background (dBA)", detail: "Detail",
    levelTitle: "Sound level", range: "Range", hour1: "Last hour",
    hours6: "Last 6 hours", hours24: "Last 24 hours", resolution: "Resolution",
    maximum: "Maximum", statsTitle: "Level statistics", loading: "Loading…",
    averageLevel: "Average level", peak: "Peak", source: "Source",
    quiet: "All quiet", heard: (names) => names,
    stopped: "Recording stopped",
    disabled: "Recognition is turned off",
    updated: (time) => `updated at ${time}`,
    stoppedSince: (time) => `recording stopped since ${time}`,
    lost: "Connection lost, trying again…",
    minutes: (n) => `${n} minutes`,
    noEvents: "No sounds recorded on this day.",
    statsHelp: "What they mean", helpIntro: "Levels in dBA over the whole day.",
    helpLeq: "Average level. Loud sounds weigh more, even when short.",
    helpMinMax: "The quietest and the loudest moment.",
    helpL10: "Exceeded only 10% of the time: the loudest moments.",
    helpL50: "Exceeded half of the time: the typical level.",
    helpL90: "Exceeded 90% of the time: the background noise.",
    export: "Export", exportTitle: "Export data", period: "Period",
    fromDay: "From day", toDay: "To day", todayOnly: "Today",
    days7: "Last 7 days", days30: "Last 30 days",
    hoursTitle: "Hours", fromHour: "From", toHour: "To",
    hoursHint: "Empty: the whole day. Applied to every day, also past midnight (22:00, 07:00).",
    format: "Format", aboutXlsx: "summary, list, levels and charts",
    aboutReport: "to print or save as PDF", aboutCsv: "only the list of sounds",
    cancel: "Cancel", preparing: "Preparing…",
    wrongDays: "The last day comes before the first.",
    tooManyDays: "You can export up to 366 days.",
    exportFailed: "Export failed. Try again shortly.",
    status: (r, mb) => `${r.bucket_months} months of archive, ` +
      `per-second detail for ${r.raw_days} days. Database: ${mb} MB.`
  }
};

function savedLanguage() {
  // Alcuni browser vietano localStorage: vale la lingua del browser.
  try { return localStorage.getItem("language"); } catch { return null; }
}

// La scelta dal menu, altrimenti la prima lingua del browser disponibile, altrimenti inglese.
const language = [savedLanguage(), ...navigator.languages.map((code) => code.split("-")[0]), "en"]
  .find((code) => Object.hasOwn(TEXTS, code ?? ""));
const T = TEXTS[language];

document.documentElement.lang = language;
for (const node of document.querySelectorAll("[data-i18n]")) {
  node.textContent = T[node.dataset.i18n];
}
const languageMenu = document.getElementById("language");
languageMenu.value = language;
languageMenu.addEventListener("change", () => {
  try { localStorage.setItem("language", languageMenu.value); } catch { return; }
  location.reload();
});
