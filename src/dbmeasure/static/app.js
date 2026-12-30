"use strict";

const token = (name) =>
  getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
const MAX_POINTS = 1500;
const TICK_SECONDS = 10800;  // una tacca ogni 3 ore
const MISSING = "--";
const OTHER = "Altro";

const el = (id) => document.getElementById(id);
let timeZone = "Europe/Rome";

function formatTs(ts, options) {
  return new Date(ts * 1000).toLocaleString(T.locale, { timeZone, ...options });
}
const fmtTime = (ts) => formatTs(ts, {
  day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"
});
const fmtClock = (ts) => formatTs(ts, {
  hour: "2-digit", minute: "2-digit", second: "2-digit"
});
const fmtHour = (ts) => formatTs(ts, { hour: "2-digit", minute: "2-digit" });
// en-CA produce AAAA-MM-GG, il formato di <input type="date">.
const today = () => new Date().toLocaleDateString("en-CA", { timeZone });

function fmtDuration(seconds) {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return seconds % 60 ? `${minutes} min ${seconds % 60} s` : `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

let levelChart = null;
let pointSources = [];  // per ogni punto del grafico, i suoni sentiti in quel tratto
let sounds = [];  // moduli attivi, dal server
let labels = {};  // traduzione delle etichette del modello
let day = { start: 0, end: 86400, events: [] };

async function getJSON(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${response.status} ${url}`);
  return response.json();
}

function setText(id, value) {
  el(id).textContent = value ?? MISSING;
}

const findSound = (name) => sounds.find((s) => s.name === name);

// I nomi salvati sono quelli dei moduli; in inglese si mostra name_en, se c'e'.
function soundName(name) {
  return (language === "en" && findSound(name)?.name_en) || name;
}

function countUnit(name) {
  const sound = findSound(name);
  return (language === "en" && sound?.count_as_en) || sound?.count_as;
}

function namedCell(name) {
  const cell = document.createElement("td");
  const box = document.createElement("span");
  box.className = "named";
  box.append(createIcon(findSound(name)?.icon ?? ""), soundName(name));
  cell.append(box);
  return cell;
}

function createSounds() {
  el("sounds").replaceChildren(...sounds.map((sound) => {
    const item = document.createElement("li");
    item.append(createIcon(sound.icon), soundName(sound.name));
    item.dataset.name = sound.name;
    return item;
  }));
  for (const sound of sounds) el("sound").add(new Option(soundName(sound.name), sound.name));
}

function showActive(active, names) {
  for (const item of el("sounds").children) {
    item.classList.toggle("active", names.includes(item.dataset.name));
  }
  let note = names.length ? T.heard(names.map(soundName).join(", ")) : T.quiet;
  if (!active) note = T.stopped;
  else if (!sounds.length) note = T.disabled;
  if (el("sounds-note").textContent !== note) setText("sounds-note", note);
}

function showLive({ latest, capture_active: active, active_sounds: names }) {
  showActive(active, names);
  el("live").classList.toggle("stale", !active);
  if (!latest) {
    setText("live-value", null);
    setText("live-time", T.noData);
    return;
  }
  setText("live-value", active ? latest.leq_a.toFixed(1) : null);
  setText("live-time", active
    ? T.updated(fmtClock(latest.ts_utc))
    : T.stoppedSince(fmtTime(latest.ts_utc)));
}

function showLost() {
  el("live").classList.add("stale");
  setText("live-value", null);
  setText("live-time", T.lost);
  showActive(false, []);
  setText("sounds-note", MISSING);
}

function showStatus(data) {
  timeZone = data.timezone;
  const r = data.retention;
  const mb = (data.storage.size_bytes / 1048576).toFixed(1);
  el("status-line").textContent = T.status(r, mb);
  el("bucket-option").textContent = T.minutes(r.bucket_minutes);
  sounds = data.sounds;
  createSounds();
  showLive(data);
}

function createLevelChart() {
  const ink = token("color-ink");
  const muted = token("color-muted");
  const mono = { family: "Atkinson Hyperlegible Mono", size: 12 };
  const sans = { family: "Host Grotesk", size: 13 };
  const axis = (extra) => ({
    ticks: { color: muted, font: mono, maxRotation: 0, ...extra },
    grid: { color: token("color-rule") }, border: { display: false }
  });
  const series = (label, color, extra) => ({
    label, data: [], borderColor: color, backgroundColor: color,
    pointRadius: 0, pointHoverRadius: 4,
    pointHoverBackgroundColor: color, pointHoverBorderColor: color, ...extra
  });
  // Il picco e' la fascia sopra il livello medio: stessa misura, stesso colore.
  levelChart = new Chart(el("chart").getContext("2d"), {
    type: "line",
    data: {
      labels: [],
      datasets: [
        series(T.averageLevel, token("color-cool"), { borderWidth: 2 }),
        series(T.peak, token("color-cool-dim"), {
          borderWidth: 1, fill: 0, backgroundColor: token("color-cool-wash")
        })
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: axis({ maxTicksLimit: 6, callback(value) { return this.getLabelForValue(value).split(", ").pop(); } }),
        y: { ...axis({ maxTicksLimit: 6 }), title: { display: true, text: "dBA", color: muted, font: sans } }
      },
      plugins: {
        legend: { align: "start", labels: { color: ink, font: sans, boxWidth: 16, boxHeight: 3 } },
        tooltip: {
          backgroundColor: token("color-paper-3"), borderColor: token("color-rule-2"),
          borderWidth: 1, cornerRadius: 6, padding: 10,
          titleColor: ink, bodyColor: ink, titleFont: sans, bodyFont: mono,
          footerColor: token("color-accent"), footerFont: sans,
          callbacks: {
            label: (item) => `${item.dataset.label}: ${item.parsed.y.toFixed(1)} dBA`,
            footer: (items) => {
              const names = pointSources[items[0]?.dataIndex];
              return names?.length ? `${T.source}: ${names.join(", ")}` : "";
            }
          }
        }
      }
    }
  });
}

// Ogni punto vale fino al successivo, ma non oltre il passo solito: dove
// l'acquisizione era ferma non si attribuiscono suoni.
function sourcesByPoint(points, events) {
  const gaps = points.slice(1).map((p, i) => p.ts_utc - points[i].ts_utc).sort((a, b) => a - b);
  const step = gaps[Math.floor(gaps.length / 2)] || 1;
  const order = sounds.map((s) => s.name);
  return points.map(({ ts_utc: from }, i) => {
    const until = Math.min(points[i + 1]?.ts_utc ?? from + step, from + step);
    const heard = new Set(events
      .filter((e) => e.start_ts < until && e.end_ts > from)
      .map((e) => e.category));
    return [...heard].sort((a, b) => order.indexOf(a) - order.indexOf(b)).map(soundName);
  });
}

async function loadLevels() {
  try {
    const seconds = Number(el("range").value);
    const resolution = el("resolution").value;
    const end = Math.floor(Date.now() / 1000);
    const data = await getJSON(
      `/api/levels?start=${end - seconds}&end=${end}&resolution=${resolution}` +
      `&limit=100000&max_points=${MAX_POINTS}`
    );
    pointSources = sourcesByPoint(data.points, data.events);
    levelChart.data.labels = data.points.map((p) => fmtTime(p.ts_utc));
    levelChart.data.datasets[0].data = data.points.map((p) => p.leq_a);
    levelChart.data.datasets[1].data = data.points.map((p) => p.max_a);
    levelChart.update();
  } catch (error) {
    console.error("loadLevels", error);
  }
}

function measuredCell(text, label) {
  const cell = document.createElement("td");
  cell.className = "measured number";
  cell.dataset.label = label;
  cell.textContent = text;
  return cell;
}

function textCell(text) {
  const cell = document.createElement("td");
  cell.textContent = text;
  return cell;
}

function fillTable(id, rows) {
  const list = rows.map((cells) => {
    const row = document.createElement("tr");
    row.append(...cells);
    return row;
  });
  if (list.length === 0) {
    const row = document.createElement("tr");
    const cell = textCell(T.noEvents);
    cell.colSpan = 6;
    cell.className = "empty";
    row.append(cell);
    list.push(row);
  }
  el(id).replaceChildren(...list);
}

const dayShare = (ts) => `${((ts - day.start) / (day.end - day.start)) * 100}%`;

function hourTicks() {
  const ticks = [];
  for (let ts = day.start; ts <= day.end; ts += TICK_SECONDS) ticks.push(ts);
  return ticks;
}

function placed(tag, ts, className = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.style.left = dayShare(ts);
  return node;
}

function laneCell(events) {
  const cell = document.createElement("td");
  const lane = document.createElement("div");
  lane.className = "lane";
  lane.append(...hourTicks().slice(1, -1).map((ts) => placed("i", ts)));
  const now = Date.now() / 1000;
  if (now > day.start && now < day.end) lane.append(placed("i", now, "clock"));
  for (const event of events) {
    const bar = placed("b", event.start_ts);
    bar.style.width = `${((Math.min(event.end_ts, day.end) - event.start_ts) / (day.end - day.start)) * 100}%`;
    lane.append(bar);
  }
  lane.addEventListener("pointermove", (pointer) => showTip(pointer, lane, events));
  lane.addEventListener("pointerdown", (pointer) => showTip(pointer, lane, events));
  lane.addEventListener("pointerleave", () => { el("tip").hidden = true; });
  cell.append(lane);
  return cell;
}

// Le barre possono essere larghe 3 pixel: si indica l'evento piu' vicino.
function showTip(pointer, lane, events) {
  const box = lane.getBoundingClientRect();
  const scale = (day.end - day.start) / box.width;
  const ts = day.start + (pointer.clientX - box.left) * scale;
  const distance = (e) => Math.max(e.start_ts - ts, ts - e.end_ts, 0) / scale;
  const event = events.reduce((a, b) => (distance(b) < distance(a) ? b : a));
  const tip = el("tip");
  tip.hidden = distance(event) > 12;
  if (tip.hidden) return;
  const detail = eventDetail(event);
  tip.textContent = `${fmtClock(event.start_ts)}, ${fmtDuration(event.end_ts - event.start_ts)}, ` +
    `${event.max_a.toFixed(0)} dBA${detail ? `, ${detail}` : ""}`;
  const left = Math.min(pointer.clientX + 12, window.innerWidth - tip.offsetWidth - 8);
  tip.style.left = `${Math.max(8, left)}px`;
  tip.style.top = `${box.top - tip.offsetHeight - 6}px`;
}

function eventDetail(event) {
  const unit = countUnit(event.category);
  if (unit && event.count) return `${event.count} ${unit}`;
  // Per i suoni non riconosciuti l'etichetta aiuta a creare un nuovo modulo.
  return event.category === OTHER ? labels[event.detail] || event.detail : "";
}

function showEvents() {
  if (!el("s-date").textContent) return;  // giornata non ancora caricata
  const chosen = el("sound").value;
  const events = day.events.filter((e) => !chosen || e.category === chosen);

  const totals = new Map();
  for (const event of events) {
    const t = totals.get(event.category) || { times: 0, seconds: 0, max: -Infinity, count: 0 };
    t.times += 1;
    t.seconds += event.end_ts - event.start_ts;
    t.max = Math.max(t.max, event.max_a);
    t.count += event.count || 0;
    t.last = event.start_ts;
    totals.set(event.category, t);
  }
  // Nell'ordine dei moduli; in coda i suoni di moduli poi rimossi.
  const names = sounds.map((s) => s.name).filter((name) => totals.has(name));
  for (const name of totals.keys()) if (!names.includes(name)) names.push(name);

  el("tip").hidden = true;
  el("hours").replaceChildren(...hourTicks().map((ts) => {
    const hour = placed("span", ts);
    hour.textContent = fmtHour(ts).slice(0, 2);
    return hour;
  }));
  fillTable("summary", names.map((name) => {
    const t = totals.get(name);
    const unit = countUnit(name);
    return [
      namedCell(name),
      laneCell(events.filter((e) => e.category === name)),
      measuredCell(unit && t.count ? `${t.times} (${t.count} ${unit})` : t.times, T.times),
      measuredCell(fmtDuration(t.seconds), T.totalDuration),
      measuredCell(t.max.toFixed(1), T.peakDba),
      measuredCell(fmtClock(t.last), T.lastTime)
    ];
  }));
  fillTable("events", events.slice().reverse().map((event) => {
    const time = textCell(fmtClock(event.start_ts));
    time.className = "measured";
    return [
      time, namedCell(event.category), textCell(eventDetail(event)),
      measuredCell(fmtDuration(event.end_ts - event.start_ts), ""),
      measuredCell(event.max_a.toFixed(1), T.peak),
      measuredCell(event.background_a.toFixed(1), T.background)
    ];
  }));
}

async function loadDay() {
  const date = el("date").value;
  if (!date) return;
  try {
    const [events, stats] = await Promise.all([
      getJSON(`/api/events?date=${date}`), getJSON(`/api/stats/day?date=${date}`)
    ]);
    if (el("date").value !== date) return;  // data cambiata nel frattempo
    day = events;
    setText("s-date", date.split("-").reverse().join("/"));
    showEvents();
    for (const [id, key] of [
      ["s-leq", "leq_a"], ["s-min", "min_a"], ["s-max", "max_a"],
      ["s-l10", "l10"], ["s-l50", "l50"], ["s-l90", "l90"]
    ]) setText(id, stats[key] === null ? null : stats[key].toFixed(1));
  } catch (error) {
    console.error("loadDay", error);
  }
}

// Il riquadro si apre sopra la "i"; sotto, se in alto non c'e' posto.
function placeHelp(change) {
  if (change.newState !== "open") return;
  const help = el("stats-help");
  const button = el("stats-info").getBoundingClientRect();
  const above = button.top - help.offsetHeight - 8;
  help.style.top = `${above > 8 ? above : button.bottom + 8}px`;
  help.style.left = `${Math.max(8, Math.min(button.left, window.innerWidth - help.offsetWidth - 8))}px`;
}

const MAX_EXPORT_DAYS = 366;
const dayNumber = (date) => Date.parse(date) / 86400000;

function openExport() {
  const chosen = el("date").value || today();
  el("x-start").value = chosen;
  el("x-end").value = chosen;
  el("x-sound").replaceChildren(...[...el("sound").options].map((o) => new Option(o.text, o.value)));
  el("x-sound").value = el("sound").value;
  el("export-problem").textContent = "";
  el("export").showModal();
}

function lastDays(count) {
  const end = today();
  el("x-end").value = end;
  el("x-start").value = new Date((dayNumber(end) - count + 1) * 86400000).toISOString().slice(0, 10);
}

async function runExport(submit) {
  submit.preventDefault();
  const query = new URLSearchParams(new FormData(el("export-form")));
  const kind = query.get("kind");
  query.delete("kind");
  for (const name of ["from", "to", "sound"]) if (!query.get(name)) query.delete(name);
  query.set("lang", language);
  const days = dayNumber(query.get("end")) - dayNumber(query.get("start")) + 1;
  const problem = days < 1 ? T.wrongDays : days > MAX_EXPORT_DAYS ? T.tooManyDays : "";
  el("export-problem").textContent = problem;
  if (problem) return;
  const url = `/export/${kind}?${query}`;
  if (kind === "html") {
    window.open(url, "_blank");
    el("export").close();
    return;
  }
  el("export-run").disabled = true;
  setText("export-run", T.preparing);
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`${response.status} ${url}`);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await response.blob());
    link.download = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition"))[1];
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    el("export").close();
  } catch (error) {
    console.error("runExport", error);
    el("export-problem").textContent = T.exportFailed;
  } finally {
    el("export-run").disabled = false;
    setText("export-run", T.export);
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  el("stats-help").addEventListener("toggle", placeHelp);
  window.addEventListener("scroll", () => el("stats-help").hidePopover(), { passive: true });
  el("export-open").addEventListener("click", openExport);
  el("export-close").addEventListener("click", () => el("export").close());
  el("export-form").addEventListener("submit", runExport);
  for (const button of document.querySelectorAll("[data-days]")) {
    button.addEventListener("click", () => lastDays(Number(button.dataset.days)));
  }
  try {
    if (language === "it") labels = await getJSON("/api/labels");
  } catch (error) { console.error(error); }
  try { showStatus(await getJSON("/api/status")); } catch (error) { console.error(error); }
  let lastToday = today();
  el("date").value = lastToday;
  el("date").addEventListener("change", loadDay);
  el("sound").addEventListener("change", showEvents);
  el("range").addEventListener("change", loadLevels);
  el("resolution").addEventListener("change", loadLevels);
  // Il grafico misura i testi: servono i caratteri gia' caricati.
  await Promise.allSettled([
    document.fonts.load('13px "Host Grotesk"'),
    document.fonts.load('12px "Atkinson Hyperlegible Mono"')
  ]);
  createLevelChart();
  await Promise.all([loadLevels(), loadDay()]);

  const stream = new EventSource("/api/stream");
  stream.onmessage = (message) => showLive(JSON.parse(message.data));
  stream.onerror = showLost;  // il browser riprova da solo
  setInterval(() => {
    // A mezzanotte segue il nuovo giorno, se si stava guardando "oggi".
    if (el("date").value === lastToday) el("date").value = today();
    lastToday = today();
    loadLevels();
    if (el("date").value === lastToday) loadDay();
  }, 30000);
});
