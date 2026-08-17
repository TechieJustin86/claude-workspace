"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

const app = {
  token: "",
  system: null,
  services: null,
  actions: [],
  projects: [],
  briefing: null,
  currentView: "overview",
  systemBusy: false,
  detailBusy: false,
  networkHistory: Array.from({ length: 22 }, () => 0),
  historyWindow: 900,
  historySamples: [],
  diskmapPath: null,
  diskmapKnownPaths: null,
  diskmapBusy: false,
  settings: {
    callsign: "OPERATOR",
    theme: "cyan",
    reducedMotion: false,
    sound: false,
  },
  timers: [],
  calendar: [],
  audio: null,
};

function formatBytes(bytes, digits = 1) {
  const value = Number(bytes || 0);
  if (!Number.isFinite(value) || value <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const power = Math.min(units.length - 1, Math.floor(Math.log(value) / Math.log(1024)));
  return `${(value / 1024 ** power).toFixed(power === 0 ? 0 : digits)} ${units[power]}`;
}

function formatRate(mbps) {
  const value = Number(mbps || 0);
  if (value >= 1000) return `${(value / 1000).toFixed(1)} Gbps`;
  if (value >= 1) return `${value.toFixed(1)} Mbps`;
  return `${Math.round(value * 1000)} Kbps`;
}

function formatUptime(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds || 0)));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (days) return `${days}d ${hours}h ${minutes}m`;
  if (hours) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
}

function formatTime(epochSeconds) {
  if (!epochSeconds) return "--";
  return new Date(epochSeconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

async function apiGet(path) {
  const response = await fetch(path, { cache: "no-store", headers: { Accept: "application/json" } });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `Request failed: ${response.status}`);
  return payload;
}

async function apiPost(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
      "X-ARES-Token": app.token,
    },
    body: JSON.stringify(payload || {}),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed: ${response.status}`);
  return data;
}

function loadLocalState() {
  try {
    const saved = JSON.parse(localStorage.getItem("ares.settings") || "{}");
    app.settings = { ...app.settings, ...saved };
  } catch (_) {}
  try {
    app.timers = JSON.parse(localStorage.getItem("ares.timers") || "[]");
    if (!Array.isArray(app.timers)) app.timers = [];
  } catch (_) { app.timers = []; }
  try {
    app.calendar = JSON.parse(localStorage.getItem("ares.calendar") || "[]");
    if (!Array.isArray(app.calendar)) app.calendar = [];
  } catch (_) { app.calendar = []; }
  applySettings();
}

function saveLocalState() {
  localStorage.setItem("ares.settings", JSON.stringify(app.settings));
  localStorage.setItem("ares.timers", JSON.stringify(app.timers));
  localStorage.setItem("ares.calendar", JSON.stringify(app.calendar));
}

function applySettings() {
  document.documentElement.dataset.theme = app.settings.theme || "cyan";
  document.documentElement.classList.toggle("reduced-motion", Boolean(app.settings.reducedMotion));
  $("#callsign-input").value = app.settings.callsign || "OPERATOR";
  $("#reduced-motion").checked = Boolean(app.settings.reducedMotion);
  $("#sound-enabled").checked = Boolean(app.settings.sound);
  $$(".theme-choice").forEach((button) => button.classList.toggle("active", button.dataset.theme === app.settings.theme));
  updateGreeting();
}

function updateGreeting() {
  const hour = new Date().getHours();
  const phrase = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const node = $("#overview-greeting");
  if (node) node.textContent = `${phrase}, ${app.settings.callsign || "Operator"}.`;
}

function toast(title, message = "", type = "info", lifetime = 3600) {
  const item = document.createElement("div");
  item.className = `toast ${type}`;
  item.innerHTML = `<i></i><div><b>${escapeHtml(title)}</b>${message ? `<p>${escapeHtml(message)}</p>` : ""}</div>`;
  $("#toast-host").appendChild(item);
  playTone(type === "error" ? 150 : type === "success" ? 560 : 330, 0.06);
  setTimeout(() => item.remove(), lifetime);
}

function initAudio() {
  if (!app.settings.sound || app.audio) return;
  try { app.audio = new (window.AudioContext || window.webkitAudioContext)(); } catch (_) {}
}

function playTone(freq = 400, duration = 0.05, volume = 0.025) {
  if (!app.settings.sound) return;
  initAudio();
  if (!app.audio) return;
  try {
    const osc = app.audio.createOscillator();
    const gain = app.audio.createGain();
    osc.type = "sine";
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(volume, app.audio.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.0001, app.audio.currentTime + duration);
    osc.connect(gain); gain.connect(app.audio.destination);
    osc.start(); osc.stop(app.audio.currentTime + duration);
  } catch (_) {}
}

async function runBoot() {
  const boot = $("#boot");
  const line = $("#boot-line");
  const bar = $("#boot-progress");
  boot.classList.remove("hidden");
  const steps = [
    ["Verifying loopback security boundary...", 14],
    ["Loading local telemetry adapters...", 31],
    ["Checking allowlisted operations layer...", 48],
    ["Calibrating workstation visualizer...", 66],
    ["Probing local model service...", 82],
    ["Command deck ready.", 100],
  ];
  for (const [text, progress] of steps) {
    line.textContent = text;
    bar.style.width = `${progress}%`;
    playTone(220 + progress * 2, 0.035, 0.015);
    await sleep(app.settings.reducedMotion ? 60 : 290);
  }
  await sleep(app.settings.reducedMotion ? 30 : 240);
  boot.classList.add("hidden");
}

function updateClock() {
  const now = new Date();
  $("#clock").textContent = now.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
  $("#date").textContent = now.toLocaleDateString([], { weekday: "short", month: "short", day: "2-digit" }).toUpperCase();
}

function readiness(system) {
  if (!system) return 0;
  let score = 100;
  const cpu = Number(system.cpu_percent || 0);
  const mem = Number(system.memory_percent || 0);
  const disk = Number(system.disk_percent || 0);
  if (cpu > 75) score -= (cpu - 75) * 0.5;
  if (mem > 75) score -= (mem - 75) * 0.55;
  if (disk > 85) score -= (disk - 85) * 0.8;
  return Math.round(clamp(score, 0, 100));
}

function readinessLabel(score) {
  if (score >= 94) return "NOMINAL";
  if (score >= 82) return "STABLE";
  if (score >= 65) return "ELEVATED";
  return "ATTENTION";
}

function setMeter(id, value) {
  const node = $(id);
  if (node) node.style.width = `${clamp(Number(value || 0), 0, 100)}%`;
}

function updateSystemUI(system) {
  if (!system) return;
  app.system = system;
  const cpu = Number(system.cpu_percent || 0);
  const memory = Number(system.memory_percent || 0);
  const disk = Number(system.disk_percent || 0);
  const net = Number(system.network_mbps || 0);
  const score = readiness(system);
  $("#host-name").textContent = system.hostname || "LOCALHOST";
  $("#footer-node").textContent = system.hostname || "LOCALHOST";
  $("#hero-cpu").textContent = `${cpu.toFixed(0)}%`;
  $("#hero-memory").textContent = `${memory.toFixed(0)}%`;
  $("#hero-disk").textContent = `${disk.toFixed(0)}%`;
  $("#hero-network").textContent = formatRate(net);
  $("#metric-cpu").textContent = `${cpu.toFixed(0)}%`;
  $("#metric-memory").textContent = `${memory.toFixed(0)}%`;
  $("#metric-disk").textContent = `${disk.toFixed(0)}%`;
  $("#metric-network").textContent = formatRate(net);
  $("#readiness-score").textContent = String(score);
  $("#readiness-label").textContent = readinessLabel(score);
  $("#platform-label").textContent = `${system.platform || "Platform"} // ${system.architecture || ""}`;
  $("#uptime-label").textContent = `Uptime ${formatUptime(system.uptime_seconds)}`;
  $("#process-count-label").textContent = `Processes ${system.process_count ?? "--"}`;
  setMeter("#meter-cpu", cpu);
  setMeter("#meter-memory", memory);
  setMeter("#meter-disk", disk);

  $("#systems-host").textContent = system.hostname || "LOCALHOST";
  $("#ring-cpu-value").textContent = `${cpu.toFixed(0)}%`;
  $("#ring-memory-value").textContent = `${memory.toFixed(0)}%`;
  $("#ring-disk-value").textContent = `${disk.toFixed(0)}%`;
  $("[data-ring='cpu']").style.setProperty("--value", `${cpu * 3.6}deg`);
  $("[data-ring='memory']").style.setProperty("--value", `${memory * 3.6}deg`);
  $("[data-ring='disk']").style.setProperty("--value", `${disk * 3.6}deg`);
  $("#detail-cores").textContent = system.logical_cores ?? "--";
  $("#detail-temp").textContent = system.temperature_c == null ? "N/A" : `${system.temperature_c}°C`;
  $("#detail-python").textContent = system.python || "--";
  $("#detail-uptime").textContent = formatUptime(system.uptime_seconds);

  app.networkHistory.push(net);
  if (app.networkHistory.length > 22) app.networkHistory.shift();
  renderNetworkSpark();

  const footer = $("#footer-message");
  footer.textContent = score >= 94 ? "ALL PRIMARY LOCAL SYSTEMS NOMINAL" : score >= 80 ? "WORKSTATION STABLE // MINOR LOAD OBSERVED" : "LOCAL RESOURCE PRESSURE REQUIRES ATTENTION";
}

function renderNetworkSpark() {
  const host = $("#network-spark");
  if (!host.children.length) {
    app.networkHistory.forEach(() => host.appendChild(document.createElement("i")));
  }
  const max = Math.max(0.1, ...app.networkHistory);
  [...host.children].forEach((bar, index) => {
    const value = app.networkHistory[index] || 0;
    bar.style.height = `${8 + (value / max) * 92}%`;
  });
}

async function pollSystem() {
  if (app.systemBusy) return;
  app.systemBusy = true;
  try {
    updateSystemUI(await apiGet("/api/system"));
  } catch (error) {
    $("#footer-message").textContent = "LOCAL TELEMETRY LINK INTERRUPTED";
  } finally { app.systemBusy = false; }
}

function renderAttention(items, selector) {
  const host = $(selector);
  const list = Array.isArray(items) ? items : [];
  host.classList.remove("skeleton-lines");
  host.innerHTML = list.map((item) => `
    <div class="attention-item ${escapeHtml(item.level || "info")}">
      <i></i><div><b>${escapeHtml(item.title || "Signal")}</b><span>${escapeHtml(item.detail || "")}</span></div>
    </div>`).join("") || `<div class="attention-item ok"><i></i><div><b>All quiet</b><span>No local alerts.</span></div></div>`;
  if (selector === "#attention-list") $("#attention-count").textContent = String(list.filter((item) => item.level !== "ok").length);
}

function renderServices(services) {
  app.services = services;
  const definitions = [
    ["ARES NODE", true, services?.ares?.version || "ONLINE"],
    ["GIT", Boolean(services?.git?.available), services?.git?.available ? "READY" : "NOT FOUND"],
    ["DOCKER", Boolean(services?.docker?.available && services?.docker?.running), !services?.docker?.available ? "NOT FOUND" : services?.docker?.running ? "RUNNING" : "STOPPED"],
  ];
  $("#service-grid").innerHTML = definitions.map(([name, online, status]) => `
    <div class="service-card ${online ? "online" : "offline"}"><i></i><span>${escapeHtml(name)}</span><b>${escapeHtml(status)}</b></div>`).join("");
}

function actionGlyph(group) {
  return ({ launch: "◇", system: "⌁", maintenance: "◫", custom: "✦" })[group] || "⌘";
}

function renderActions(actions) {
  app.actions = Array.isArray(actions) ? actions : [];
  $("#action-count").textContent = String(app.actions.length);
  $("#actions-grid").innerHTML = app.actions.map((action) => `
    <button class="action-card" data-action-id="${escapeHtml(action.id)}" ${action.enabled ? "" : "disabled"}>
      <span class="action-glyph">${actionGlyph(action.group)}</span>
      <b>${escapeHtml(action.label)}</b>
      <span>${escapeHtml(action.description)}</span>
      <small>${escapeHtml(action.custom ? "custom allowlist" : action.group || "local")}${action.enabled ? "" : " // disabled"}</small>
    </button>`).join("");
  const quickIds = ["open_downloads", "task_manager", "terminal", "backup_ares"];
  $("#quick-actions").innerHTML = quickIds.map((id) => app.actions.find((item) => item.id === id)).filter(Boolean).map((action) => `
    <button class="quick-action" data-action-id="${escapeHtml(action.id)}"><span>${escapeHtml(action.label)}</span><small>${escapeHtml(action.description)}</small></button>`).join("");
}

async function executeAction(actionId) {
  if (!actionId) return;
  if (actionId === "clear_archive" && !window.confirm("Clear the local ARES event archive? This only affects ARES's own log.")) return;
  const action = app.actions.find((item) => item.id === actionId);
  try {
    const result = await apiPost("/api/action", { action: actionId });
    toast(action?.label || "Operation complete", result.message || "Completed.", "success");
    await refreshArchive();
    if (actionId === "clear_archive") renderTimeline([], "#archive-timeline");
  } catch (error) {
    toast("Operation failed", error.message, "error", 5000);
  }
}

function renderDownloads(downloads, selector) {
  const list = Array.isArray(downloads) ? downloads : [];
  const host = $(selector);
  host.innerHTML = list.map((item) => `
    <div class="compact-row"><b>${escapeHtml(item.name)}</b><span>${formatBytes(item.bytes)}</span><small>${new Date(item.modified * 1000).toLocaleString()}</small></div>`).join("") || `<div class="compact-row"><b>No recent files detected</b><span>--</span></div>`;
  if (selector === "#overview-downloads") $("#download-count").textContent = String(list.length);
}

function renderProcesses(processes) {
  const rows = Array.isArray(processes) ? processes : [];
  $("#process-table").innerHTML = rows.map((item) => `
    <tr><td title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</td><td>${escapeHtml(item.pid)}</td><td>${formatBytes(item.memory_bytes)}</td><td>${item.cpu_percent == null ? "--" : `${Number(item.cpu_percent).toFixed(1)}%`}</td></tr>`).join("") || `<tr><td colspan="4">Process telemetry is unavailable on this platform.</td></tr>`;
}

function renderConnections(connections) {
  const rows = Array.isArray(connections) ? connections : [];
  $("#connections-table").innerHTML = rows.map((item) => `
    <tr><td>${escapeHtml(item.state || "--")}</td><td title="${escapeHtml(item.local)}">${escapeHtml(item.local)}</td><td title="${escapeHtml(item.remote)}">${escapeHtml(item.remote)}</td><td>${escapeHtml(item.pid ?? "--")}</td></tr>`).join("") || `<tr><td colspan="4">No TCP connection table entries were returned.</td></tr>`;
}

function renderStorage(storage) {
  if (!storage) return;
  const drive = storage.drive || {};
  $("#drive-usage").textContent = `${Number(drive.percent || 0).toFixed(0)}%`;
  $("#drive-meter").style.width = `${clamp(Number(drive.percent || 0), 0, 100)}%`;
  $("#drive-detail").textContent = `${formatBytes(drive.used)} used // ${formatBytes(drive.free)} free // ${formatBytes(drive.total)} total`;
  const folders = Array.isArray(storage.folders) ? storage.folders : [];
  const max = Math.max(1, ...folders.map((item) => Number(item.bytes || 0)));
  $("#folder-storage").innerHTML = folders.map((item) => `
    <div class="folder-row"><span>${escapeHtml(item.name)}</span><div class="folder-bar"><i style="width:${clamp((Number(item.bytes || 0) / max) * 100, 0, 100)}%"></i></div><b>${formatBytes(item.bytes)}${item.sampled ? " +" : ""}</b></div>`).join("");
}

function renderStorageIntel(deep) {
  if (!deep) return;
  const forecast = deep.low_space_forecast || {};
  $("#drive-forecast").textContent = `Forecast: ${forecast.message || "Unavailable."}`;

  const files = (Array.isArray(deep.largest_files) ? deep.largest_files : []).map((item) => ({ ...item, kind: "file" }));
  const folders = (Array.isArray(deep.largest_folders) ? deep.largest_folders : []).map((item) => ({ ...item, kind: "folder" }));
  const items = [...folders, ...files].sort((a, b) => Number(b.bytes || 0) - Number(a.bytes || 0)).slice(0, 8);
  const max = Math.max(1, ...items.map((item) => Number(item.bytes || 0)));
  $("#largest-items-count").textContent = String(files.length + folders.length);
  $("#largest-items-list").innerHTML = items.map((item) => `
    <div class="folder-row"><span title="${escapeHtml(item.name)}">${item.kind === "folder" ? "◇ " : ""}${escapeHtml(item.name)}</span><div class="folder-bar"><i style="width:${clamp((Number(item.bytes || 0) / max) * 100, 0, 100)}%"></i></div><b>${formatBytes(item.bytes)}</b></div>`).join("")
    || `<div class="folder-row"><span>No large items found</span></div>`;

  const stale = Array.isArray(deep.stale_downloads) ? deep.stale_downloads : [];
  $("#stale-downloads-count").textContent = String(stale.length);
  $("#stale-downloads-list").innerHTML = stale.slice(0, 6).map((item) => `
    <div class="compact-row"><b title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</b><span>${formatBytes(item.bytes)}</span></div>`).join("")
    || `<div class="compact-row"><b>Nothing older than ${deep.stale_download_days || 30} days</b><span>--</span></div>`;

  const dupes = Array.isArray(deep.duplicate_candidates) ? deep.duplicate_candidates : [];
  $("#duplicates-count").textContent = String(dupes.length);
  $("#duplicates-list").innerHTML = dupes.slice(0, 6).map((item) => `
    <div class="compact-row"><b title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</b><span>${item.count}&times; // ${formatBytes(item.bytes)} each</span></div>`).join("")
    || `<div class="compact-row"><b>No likely duplicates found</b><span>--</span></div>`;
}

function drawHistoryChart(samples) {
  app.historySamples = Array.isArray(samples) ? samples : [];
  const w = historyCanvasW, h = historyCanvasH;
  historyCtx.clearRect(0, 0, w, h);
  $("#history-empty").classList.toggle("hidden", app.historySamples.length >= 2);
  if (!w || !h || app.historySamples.length < 2) return;

  const times = app.historySamples.map((item) => Number(item.time || 0));
  const minT = Math.min(...times), maxT = Math.max(...times);
  const span = Math.max(1, maxT - minT);
  const padL = 3, padR = 3, padT = 6, padB = 6;
  const plotW = w - padL - padR, plotH = h - padT - padB;
  const xFor = (t) => padL + ((t - minT) / span) * plotW;
  const yFor = (value) => padT + (1 - clamp(Number(value || 0), 0, 100) / 100) * plotH;

  historyCtx.strokeStyle = "rgba(105,244,255,.08)";
  historyCtx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = padT + (plotH / 4) * i;
    historyCtx.beginPath(); historyCtx.moveTo(padL, y); historyCtx.lineTo(w - padR, y); historyCtx.stroke();
  }

  const series = [
    ["disk_percent", cssVar("--warn") || "#ffb75c"],
    ["memory_percent", cssVar("--ok") || "#72ffd1"],
    ["cpu_percent", cssVar("--accent") || "#69f4ff"],
  ];
  for (const [key, color] of series) {
    historyCtx.beginPath();
    app.historySamples.forEach((item, index) => {
      const x = xFor(Number(item.time || 0));
      const y = yFor(item[key]);
      if (index === 0) historyCtx.moveTo(x, y); else historyCtx.lineTo(x, y);
    });
    historyCtx.strokeStyle = color;
    historyCtx.lineWidth = 1.6;
    historyCtx.stroke();
  }
}

async function refreshTelemetryHistory() {
  try {
    const data = await apiGet(`/api/telemetry?window=${app.historyWindow}`);
    drawHistoryChart(data.samples);
  } catch (_) {
    drawHistoryChart([]);
  }
}

async function refreshSystemDetails() {
  if (app.detailBusy) return;
  app.detailBusy = true;
  try {
    const [processes, storage, connections, deep] = await Promise.all([
      apiGet("/api/processes?limit=35"),
      apiGet("/api/storage"),
      apiGet("/api/connections?limit=40"),
      apiGet("/api/storage/deep"),
    ]);
    renderProcesses(processes.processes);
    renderStorage(storage);
    renderConnections(connections.connections);
    renderStorageIntel(deep);
    await refreshTelemetryHistory();
  } catch (error) {
    toast("System detail refresh failed", error.message, "error");
  } finally { app.detailBusy = false; }
}

function squarify(items, x, y, w, h) {
  const total = items.reduce((sum, item) => sum + item.bytes, 0);
  if (total <= 0 || !items.length || w <= 0 || h <= 0) return [];
  const scale = (w * h) / total;
  const scaled = items.map((item) => ({ item, area: Math.max(item.bytes * scale, 0.01) }));

  const worstRatio = (row, length) => {
    const sum = row.reduce((s, r) => s + r.area, 0);
    if (sum <= 0 || length <= 0) return Infinity;
    const rowMax = Math.max(...row.map((r) => r.area));
    const rowMin = Math.min(...row.map((r) => r.area));
    return Math.max((length * length * rowMax) / (sum * sum), (sum * sum) / (length * length * rowMin));
  };

  const rects = [];
  let remaining = scaled.slice();
  let rx = x, ry = y, rw = w, rh = h;

  while (remaining.length) {
    const length = Math.min(rw, rh);
    let row = [remaining[0]];
    let i = 1;
    while (i < remaining.length) {
      const candidate = row.concat(remaining[i]);
      if (worstRatio(candidate, length) <= worstRatio(row, length)) { row = candidate; i++; }
      else break;
    }
    const rowSum = row.reduce((s, r) => s + r.area, 0);
    const rowThickness = rw <= rh ? (rh > 0 ? rowSum / rw : 0) : (rw > 0 ? rowSum / rh : 0);
    let offset = 0;
    for (const entry of row) {
      const entryLength = rowThickness > 0 ? entry.area / rowThickness : 0;
      if (rw <= rh) rects.push({ x: rx + offset, y: ry, w: entryLength, h: rowThickness, item: entry.item });
      else rects.push({ x: rx, y: ry + offset, w: rowThickness, h: entryLength, item: entry.item });
      offset += entryLength;
    }
    if (rw <= rh) { ry += rowThickness; rh -= rowThickness; }
    else { rx += rowThickness; rw -= rowThickness; }
    remaining = remaining.slice(row.length);
  }
  return rects;
}

function diskmapCellClass(item) {
  if (item.kind === "other") return "is-other";
  return item.kind === "folder" ? "is-folder" : "is-file";
}

function renderDiskmapCells() {
  const host = $("#diskmap-cells");
  const stage = $("#diskmap-stage");
  const data = app.diskmapData;
  const empty = $("#diskmap-empty");
  if (!data) return;
  const items = (Array.isArray(data.children) ? data.children : []).filter((item) => Number(item.bytes) > 0);
  if (!items.length) {
    host.innerHTML = "";
    empty.textContent = "This folder has no scannable content.";
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");
  const rect = stage.getBoundingClientRect();
  const placed = squarify(items, 0, 0, rect.width, rect.height);
  host.innerHTML = placed.filter((cell) => cell.w >= 1 && cell.h >= 1).map(({ x, y, w, h, item }) => {
    const showText = w > 48 && h > 24;
    return `<div class="diskmap-cell ${diskmapCellClass(item)}" style="left:${x}px;top:${y}px;width:${w}px;height:${h}px"
      data-diskmap-cell data-path="${item.path ? escapeHtml(item.path) : ""}" data-kind="${item.kind}"
      data-name="${escapeHtml(item.name)}" data-bytes="${item.bytes}">
      ${showText ? `<span>${escapeHtml(item.name)}</span><small>${formatBytes(item.bytes)}</small>` : ""}
    </div>`;
  }).join("");
}

function renderDiskmapBreadcrumb() {
  const data = app.diskmapData;
  const host = $("#diskmap-breadcrumb");
  if (!data) { host.innerHTML = ""; return; }
  const parts = data.path.split(/[\\/]/).filter(Boolean);
  let acc = "";
  const segments = parts.map((part, index) => {
    acc = index === 0 && /^[A-Za-z]:$/.test(part) ? `${part}\\` : (acc.endsWith("\\") ? acc + part : `${acc}\\${part}`);
    return { label: part, path: acc };
  });
  host.innerHTML = segments.map((seg, index) => `${index > 0 ? '<span class="sep">/</span>' : ""}<button data-diskmap-path="${escapeHtml(seg.path)}">${escapeHtml(seg.label)}</button>`).join("");
}

async function diskmapLoad(rawPath) {
  const targetPath = (rawPath || "").trim();
  if (!targetPath || app.diskmapBusy) return;
  app.diskmapBusy = true;
  $("#diskmap-loading").classList.remove("hidden");
  $("#diskmap-empty").classList.add("hidden");
  try {
    const data = await apiGet(`/api/treemap?path=${encodeURIComponent(targetPath)}`);
    app.diskmapPath = data.path;
    app.diskmapData = data;
    $("#diskmap-path-input").value = data.path;
    $("#diskmap-up").disabled = !data.parent;
    renderDiskmapBreadcrumb();
    renderDiskmapCells();
    if (data.truncated) toast("Large folder", "This scan hit a bound and only shows a partial picture — still useful, just not exhaustive.", "info");
  } catch (error) {
    $("#diskmap-cells").innerHTML = "";
    $("#diskmap-empty").textContent = `Could not scan that path: ${error.message}`;
    $("#diskmap-empty").classList.remove("hidden");
    toast("Disk map scan failed", error.message, "error", 6000);
  } finally {
    $("#diskmap-loading").classList.add("hidden");
    app.diskmapBusy = false;
  }
}

async function diskmapEnter() {
  if (!app.diskmapKnownPaths) {
    try { app.diskmapKnownPaths = (await apiGet("/api/storage")).known_paths || {}; } catch (_) { app.diskmapKnownPaths = {}; }
  }
  if (app.diskmapData) renderDiskmapCells();
}

function renderTimeline(events, selector) {
  const list = Array.isArray(events) ? events : [];
  $(selector).innerHTML = list.map((event) => `
    <div class="timeline-item"><time>${formatTime(event.time)}</time><i></i><div><b>${escapeHtml(event.message || event.kind || "Event")}</b><small>${escapeHtml(event.kind || "local")}</small></div></div>`).join("") || `<div class="timeline-item"><time>--</time><i></i><div><b>No local events recorded.</b></div></div>`;
}

async function refreshArchive() {
  try {
    const data = await apiGet("/api/events?limit=150");
    renderTimeline(data.events, "#archive-timeline");
    renderTimeline((data.events || []).filter((item) => item.kind === "action").slice(0, 20), "#action-log");
  } catch (_) {}
}

function relativeTime(epochSeconds) {
  if (!epochSeconds) return "unknown";
  const diffMs = Date.now() - epochSeconds * 1000;
  const minutes = Math.floor(diffMs / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}mo ago`;
  return `${Math.floor(months / 12)}y ago`;
}

function getPinnedProjectIds() {
  try { return new Set(JSON.parse(localStorage.getItem("ares.pinnedProjects") || "[]")); }
  catch (_) { return new Set(); }
}

function togglePinnedProject(id) {
  const pinned = getPinnedProjectIds();
  if (pinned.has(id)) pinned.delete(id); else pinned.add(id);
  localStorage.setItem("ares.pinnedProjects", JSON.stringify([...pinned]));
}

function projectMatchesSearch(project, query) {
  if (!query) return true;
  const haystack = `${project.name} ${project.path} ${project.git?.branch || ""}`.toLowerCase();
  return haystack.includes(query);
}

function sortProjects(list, mode) {
  const sorted = list.slice();
  if (mode === "name") sorted.sort((a, b) => a.name.localeCompare(b.name));
  else if (mode === "recent") sorted.sort((a, b) => (b.git?.last_commit_epoch || 0) - (a.git?.last_commit_epoch || 0));
  else sorted.sort((a, b) => (b.attention?.score || 0) - (a.attention?.score || 0));
  const pinned = getPinnedProjectIds();
  sorted.sort((a, b) => Number(pinned.has(b.id)) - Number(pinned.has(a.id)));
  return sorted;
}

function renderProjects(projects) {
  if (Array.isArray(projects)) app.projects = projects;
  renderProjectsFiltered();
  renderBriefingProjects(app.projects);
}

function renderProjectsFiltered() {
  const host = $("#projects-grid");
  const empty = $("#project-empty");
  host.classList.toggle("hidden", app.projects.length === 0);
  empty.classList.toggle("hidden", app.projects.length > 0);
  if (!app.projects.length) { host.innerHTML = ""; return; }

  const query = ($("#project-search")?.value || "").trim().toLowerCase();
  const sortMode = $("#project-sort")?.value || "attention";
  const filtered = app.projects.filter((project) => projectMatchesSearch(project, query));
  const list = sortProjects(filtered, sortMode);
  const pinned = getPinnedProjectIds();

  if (!list.length) {
    host.innerHTML = `<div class="compact-row"><b>No projects match "${escapeHtml(query)}"</b><span>--</span></div>`;
    return;
  }
  host.innerHTML = list.map((project) => {
    const git = project.git || {};
    const attention = project.attention || { level: "info", reasons: [] };
    const commits = Array.isArray(git.recent) ? git.recent : [];
    const isPinned = pinned.has(project.id);
    const changeSummary = git.is_git ? `${git.staged || 0} / ${git.unstaged || 0} / ${git.untracked || 0}` : "--";
    const attentionText = attention.reasons?.length ? attention.reasons.join(", ") : (git.is_git ? "All clear" : "Not a Git repository");
    return `
      <article class="glass-panel project-card">
        <div class="project-head">
          <div><h3>${escapeHtml(project.name)}</h3><div class="project-path" title="${escapeHtml(project.path)}">${escapeHtml(project.path)}</div></div>
          <div class="project-head-actions">
            <button class="pin-button ${isPinned ? "active" : ""}" data-project-pin="${escapeHtml(project.id)}" title="${isPinned ? "Unpin" : "Pin to top"}" aria-label="Pin project">&#9733;</button>
            <span class="git-badge">${git.is_git ? "GIT" : "FOLDER"}</span>
          </div>
        </div>
        <div class="attention-chip ${attention.level}"><i></i><span>${escapeHtml(attentionText)}</span></div>
        <div class="project-status-grid">
          <div><span>BRANCH</span><b>${escapeHtml(git.branch || "--")}</b></div>
          <div><span>CHANGES</span><b title="staged / unstaged / untracked">${changeSummary}</b></div>
          <div><span>SYNC</span><b>${git.is_git ? `+${git.ahead || 0}/-${git.behind || 0}` : "--"}</b></div>
        </div>
        <div class="project-meta-row">${git.is_git ? `Last commit ${relativeTime(git.last_commit_epoch)}` : "&nbsp;"}</div>
        <div class="commit-list">${commits.map((commit) => `<div class="commit-row"><code>${escapeHtml(commit.hash)}</code><span title="${escapeHtml(commit.subject)}">${escapeHtml(commit.subject)}</span></div>`).join("") || `<div class="commit-row"><code>--</code><span>${git.is_git ? "No commit history returned" : "Not a Git repository"}</span></div>`}</div>
        <div class="project-actions">
          <button class="primary-button" data-project-open="${escapeHtml(project.id)}">Open</button>
          <button class="ghost-button" data-project-terminal="${escapeHtml(project.id)}">Terminal</button>
          <button class="danger-button" data-project-remove="${escapeHtml(project.id)}">Remove</button>
        </div>
      </article>`;
  }).join("");
}

async function refreshProjects() {
  try {
    const data = await apiGet("/api/projects");
    renderProjects(data.projects);
  } catch (error) { toast("Project telemetry failed", error.message, "error"); }
}

async function openProjectTerminal(id) {
  try {
    const data = await apiPost("/api/project/terminal", { id });
    toast("Terminal opened", data.message || "Opened.", "success");
  } catch (error) { toast("Could not open terminal", error.message, "error"); }
}

async function addProject() {
  const path = $("#project-path").value.trim();
  const name = $("#project-name").value.trim();
  if (!path) { toast("Path required", "Enter an absolute local folder path.", "error"); return; }
  try {
    const data = await apiPost("/api/project/add", { path, name: name || null });
    $("#project-dialog").close();
    $("#project-path").value = "";
    $("#project-name").value = "";
    toast("Project registered", data.project?.name || path, "success");
    await refreshProjects();
  } catch (error) { toast("Could not register project", error.message, "error", 5000); }
}

async function removeProject(id) {
  const project = app.projects.find((item) => item.id === id);
  if (!window.confirm(`Remove ${project?.name || "this project"} from ARES? The folder will not be changed.`)) return;
  try {
    await apiPost("/api/project/remove", { id });
    toast("Project removed", "The local folder was not modified.", "success");
    await refreshProjects();
  } catch (error) { toast("Remove failed", error.message, "error"); }
}

async function openProject(id) {
  try {
    const data = await apiPost("/api/project/open", { id });
    toast("Project opened", data.message || "Opened local folder.", "success");
  } catch (error) { toast("Open failed", error.message, "error"); }
}

function renderBriefingProjects(projects) {
  const host = $("#briefing-project-list");
  if (!host) return;
  host.innerHTML = (projects || []).map((project) => {
    const git = project.git || {};
    const status = !project.exists ? "MISSING" : git.is_git ? `${git.branch || "git"} // ${git.dirty || 0} modified` : "LOCAL FOLDER";
    return `<div class="compact-row"><b>${escapeHtml(project.name)}</b><span>${escapeHtml(status)}</span></div>`;
  }).join("") || `<div class="compact-row"><b>No projects registered</b><span>--</span></div>`;
}

function weatherStatusText(data) {
  if (!data || !data.enabled) return "OFF";
  if (!data.configured) return "NO LOCATION";
  if (data.available === false) return "UNAVAILABLE";
  return "LIVE";
}

function renderWeather(data) {
  app.weather = data;
  const badge = $("#weather-status-badge");
  const body = $("#weather-body");
  const overviewLabel = $("#overview-weather-label");
  if (badge) badge.textContent = weatherStatusText(data);

  if (!data || !data.enabled) {
    if (body) body.innerHTML = `<p class="feature-note">Off by default. Set a location in Settings to enable &mdash; nothing is fetched until you do, then it refreshes on its own schedule from Open-Meteo only.</p>`;
    overviewLabel?.classList.add("hidden");
    return;
  }
  if (!data.configured) {
    if (body) body.innerHTML = `<p class="feature-note">Enabled, but no location set yet. Add one in Settings.</p>`;
    overviewLabel?.classList.add("hidden");
    return;
  }
  if (data.available === false) {
    if (body) body.innerHTML = `<p class="feature-note">Could not reach Open-Meteo: ${escapeHtml(data.error || "unknown error")}. Will retry automatically.</p>`;
    overviewLabel?.classList.add("hidden");
    return;
  }
  const days = Array.isArray(data.daily) ? data.daily : [];
  if (body) body.innerHTML = `
    <div class="weather-now"><b>${Math.round(data.temperature_f)}&deg;F</b><span>${escapeHtml(data.condition || "--")}</span></div>
    <div class="weather-location">${escapeHtml(data.location_name || "")}</div>
    <div class="weather-meta"><span>Humidity ${data.humidity_percent ?? "--"}%</span><span>Wind ${data.wind_mph ?? "--"} mph</span></div>
    <div class="weather-outlook">${days.map((day) => `
      <div class="weather-day"><span>${new Date(`${day.date}T00:00:00`).toLocaleDateString([], { weekday: "short" })}</span><b>${Math.round(day.high)}&deg;</b><small>${Math.round(day.low)}&deg; &middot; ${escapeHtml(day.condition || "")}</small></div>`).join("")}</div>`;
  if (overviewLabel) {
    overviewLabel.textContent = `Weather ${Math.round(data.temperature_f)}°F ${data.condition || ""}`;
    overviewLabel.classList.remove("hidden");
  }
}

async function refreshWeather() {
  try { renderWeather(await apiGet("/api/weather")); }
  catch (_) { renderWeather({ enabled: false }); }
}

function renderNews(data) {
  const feeds = Array.isArray(data?.feeds) ? data.feeds : [];
  const badge = $("#news-status-badge");
  if (badge) badge.textContent = `${feeds.length} FEED${feeds.length === 1 ? "" : "S"}`;
  const list = $("#news-list");
  if (!list) return;
  if (!feeds.length) {
    list.innerHTML = `<p class="feature-note">No feeds added. Add one in Settings &mdash; ARES only contacts URLs you explicitly add.</p>`;
    return;
  }
  list.innerHTML = feeds.map((feed) => {
    const name = feed.label || feed.url;
    const items = Array.isArray(feed.items) ? feed.items : [];
    const body = feed.error
      ? `<p class="feature-note">Could not fetch: ${escapeHtml(feed.error)}</p>`
      : (items.map((item) => `
          <div class="compact-row">
            ${item.link ? `<a class="feed-item-title" href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>` : `<b>${escapeHtml(item.title)}</b>`}
          </div>`).join("") || `<p class="feature-note">No headlines returned yet.</p>`);
    return `
      <div class="feed-group">
        <div class="feed-group-header"><span>${escapeHtml(name)}</span><b>${items.length}</b></div>
        <div class="feed-group-items">${body}</div>
      </div>`;
  }).join("");
}

async function refreshNews() {
  try { renderNews(await apiGet("/api/feeds")); }
  catch (_) { renderNews({ feeds: [] }); }
}

async function refreshWeatherSettingsUI() {
  try {
    const data = await apiGet("/api/weather");
    $("#settings-weather-state").textContent = data.enabled ? "ON" : "OFF";
    if (data.location_name) $("#weather-location-input").value = data.location_name;
  } catch (_) {}
}

async function refreshFeedsSettingsUI() {
  try {
    const data = await apiGet("/api/feeds");
    const feeds = Array.isArray(data.feeds) ? data.feeds : [];
    $("#settings-feeds-count").textContent = String(feeds.length);
    $("#settings-feeds-list").innerHTML = feeds.map((feed) => `
      <div class="compact-row"><b>${escapeHtml(feed.label || feed.url)}</b><span><button class="ghost-button" data-feed-remove="${escapeHtml(feed.id)}">Remove</button></span></div>`).join("")
      || `<p class="feature-note">No feeds yet.</p>`;
  } catch (_) {}
}

async function setWeather(enabled, query) {
  try {
    await apiPost("/api/settings/weather", { enabled, query: query || null });
    toast(enabled ? "Weather enabled" : "Weather disabled", enabled ? "Fetching current conditions." : "No longer fetching anything.", "success");
    await Promise.all([refreshWeather(), refreshWeatherSettingsUI()]);
  } catch (error) { toast("Weather settings failed", error.message, "error", 6000); }
}

async function addFeed() {
  const url = $("#feed-url-input").value.trim();
  const label = $("#feed-label-input").value.trim();
  if (!url) { toast("Feed URL required", "Paste an RSS or Atom feed URL.", "error"); return; }
  try {
    await apiPost("/api/feeds/add", { url, label: label || null });
    $("#feed-url-input").value = ""; $("#feed-label-input").value = "";
    toast("Feed added", label || url, "success");
    await Promise.all([refreshNews(), refreshFeedsSettingsUI()]);
  } catch (error) { toast("Could not add feed", error.message, "error", 6000); }
}

async function removeFeed(id) {
  try {
    await apiPost("/api/feeds/remove", { id });
    toast("Feed removed", "", "success");
    await Promise.all([refreshNews(), refreshFeedsSettingsUI()]);
  } catch (error) { toast("Remove failed", error.message, "error"); }
}

async function refreshBriefing() {
  try {
    const data = await apiGet("/api/briefing");
    app.briefing = data;
    renderAttention(data.attention, "#attention-list");
    renderAttention(data.attention, "#briefing-attention-list");
    renderServices(data.services || {});
    renderDownloads(data.downloads || [], "#overview-downloads");
    renderDownloads(data.downloads || [], "#briefing-download-list");
    renderProjects(data.projects || []);
    renderTimeline(data.events || [], "#action-log");
    if (data.storage) renderStorage(data.storage);
  } catch (error) { toast("Briefing unavailable", error.message, "error"); }
  refreshWeather();
  refreshNews();
}

function renderTimers() {
  const now = Date.now();
  app.timers = app.timers.filter((timer) => timer && Number(timer.end) > now - 3600000);
  const host = $("#timer-list");
  host.innerHTML = app.timers.map((timer) => {
    const remaining = Math.max(0, Number(timer.end) - now);
    const minutes = Math.floor(remaining / 60000);
    const seconds = Math.floor((remaining % 60000) / 1000);
    return `<div class="timer-item" data-timer-id="${escapeHtml(timer.id)}"><b>${escapeHtml(timer.label)}</b><time>${String(minutes).padStart(2,"0")}:${String(seconds).padStart(2,"0")}</time><button data-timer-remove="${escapeHtml(timer.id)}" aria-label="Remove timer">×</button></div>`;
  }).join("") || `<div class="compact-row"><b>No active timers</b><span>--</span></div>`;
  saveLocalState();
}

function tickTimers() {
  const now = Date.now();
  for (const timer of app.timers) {
    if (!timer.fired && now >= Number(timer.end)) {
      timer.fired = true;
      toast("Timer complete", timer.label || "ARES timer", "success", 7000);
      playTone(760, 0.18, 0.05);
    }
  }
  renderTimers();
}

function startTimer(event) {
  event.preventDefault();
  const label = $("#timer-label").value.trim() || "Timer";
  const minutes = clamp(Number($("#timer-minutes").value || 25), 1, 1440);
  app.timers.push({ id: crypto.randomUUID ? crypto.randomUUID() : String(Date.now()), label, end: Date.now() + minutes * 60000, fired: false });
  $("#timer-label").value = "";
  renderTimers();
  toast("Timer started", `${label} // ${minutes} min`, "success");
}

function unfoldIcs(text) {
  return text.replace(/\r?\n[ \t]/g, "");
}

function parseIcsDate(value) {
  if (!value) return null;
  const raw = value.split(":").pop();
  if (!raw) return null;
  const z = raw.endsWith("Z");
  const clean = raw.replace(/Z$/, "");
  const match = clean.match(/^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?)?/);
  if (!match) return null;
  const [, y, m, d, hh = "00", mm = "00", ss = "00"] = match;
  return z ? Date.UTC(+y, +m - 1, +d, +hh, +mm, +ss) : new Date(+y, +m - 1, +d, +hh, +mm, +ss).getTime();
}

function parseIcs(text) {
  const source = unfoldIcs(text);
  const blocks = source.split("BEGIN:VEVENT").slice(1).map((block) => block.split("END:VEVENT")[0]);
  const events = [];
  for (const block of blocks) {
    const lines = block.split(/\r?\n/).filter(Boolean);
    const field = (prefix) => {
      const line = lines.find((entry) => entry.startsWith(prefix + ":") || entry.startsWith(prefix + ";"));
      return line ? line.slice(line.indexOf(":") + 1).replaceAll("\\,", ",").replaceAll("\\n", " ") : "";
    };
    const start = parseIcsDate(field("DTSTART"));
    if (!start) continue;
    events.push({ summary: field("SUMMARY") || "Calendar event", start, end: parseIcsDate(field("DTEND")) });
  }
  return events.sort((a, b) => a.start - b.start).slice(0, 120);
}

function renderCalendar() {
  const now = Date.now() - 6 * 3600000;
  const upcoming = app.calendar.filter((event) => Number(event.start) >= now).slice(0, 12);
  $("#calendar-events").innerHTML = upcoming.map((event) => `
    <div class="compact-row"><b>${escapeHtml(event.summary)}</b><span>${new Date(event.start).toLocaleString([], { month:"short", day:"numeric", hour:"2-digit", minute:"2-digit" })}</span></div>`).join("") || `<div class="compact-row"><b>No imported upcoming events</b><span>--</span></div>`;
}

async function importIcs(file) {
  try {
    const text = await file.text();
    const events = parseIcs(text);
    app.calendar = events;
    saveLocalState();
    renderCalendar();
    toast("Calendar imported", `${events.length} local event${events.length === 1 ? "" : "s"} parsed in-browser.`, "success");
  } catch (error) { toast("Calendar import failed", error.message, "error"); }
}

function switchView(name) {
  if (!name || !$( `[data-view-panel="${name}"]` )) return;
  app.currentView = name;
  $$(`[data-view-panel]`).forEach((panel) => panel.classList.toggle("active", panel.dataset.viewPanel === name));
  $$(".nav-button[data-view]").forEach((button) => button.classList.toggle("active", button.dataset.view === name));
  playTone(310, 0.035, 0.012);
  if (name === "systems") { resizeHistoryCanvas(); refreshSystemDetails(); }
  if (name === "diskmap") diskmapEnter();
  if (name === "projects") refreshProjects();
  if (name === "briefing") refreshBriefing();
  if (name === "archive") refreshArchive();
  if (name === "settings") { refreshWeatherSettingsUI(); refreshFeedsSettingsUI(); }
}

function toggleFullscreen() {
  if (!document.fullscreenElement) document.documentElement.requestFullscreen?.();
  else document.exitFullscreen?.();
}

function closeProjectDialog() {
  const dialog = $("#project-dialog");
  if (dialog?.open) dialog.close("cancel");
}

function bindProjectDialog() {
  const dialog = $("#project-dialog");
  const form = $("#project-form");
  if (!dialog || !form) return;

  // The close and Cancel buttons live inside a form with a required path field.
  // Their default submit behavior can trigger browser validation and trap the modal.
  // Prevent submission explicitly and close the dialog ourselves.
  dialog.querySelectorAll('button[value="cancel"]').forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      closeProjectDialog();
    });
  });

  // Escape should always dismiss the modal, regardless of input validation state.
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeProjectDialog();
  });

  // Clicking the native dialog backdrop dismisses it too.
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) closeProjectDialog();
  });

  // "Register project" is the form's only submit control, so both clicking it
  // and pressing Enter in either field fire this same submit event.
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    addProject();
  });
}

function bindEvents() {
  document.addEventListener("click", (event) => {
    const nav = event.target.closest("[data-view]");
    if (nav) switchView(nav.dataset.view);
    const jump = event.target.closest("[data-jump]");
    if (jump) switchView(jump.dataset.jump);
    const action = event.target.closest("[data-action-id]");
    if (action && !action.disabled) executeAction(action.dataset.actionId);
    const projectOpen = event.target.closest("[data-project-open]");
    if (projectOpen) openProject(projectOpen.dataset.projectOpen);
    const projectRemove = event.target.closest("[data-project-remove]");
    if (projectRemove) removeProject(projectRemove.dataset.projectRemove);
    const projectTerminal = event.target.closest("[data-project-terminal]");
    if (projectTerminal) openProjectTerminal(projectTerminal.dataset.projectTerminal);
    const projectPin = event.target.closest("[data-project-pin]");
    if (projectPin) { togglePinnedProject(projectPin.dataset.projectPin); renderProjectsFiltered(); }
    const feedRemove = event.target.closest("[data-feed-remove]");
    if (feedRemove) removeFeed(feedRemove.dataset.feedRemove);
    const timerRemove = event.target.closest("[data-timer-remove]");
    if (timerRemove) {
      app.timers = app.timers.filter((timer) => timer.id !== timerRemove.dataset.timerRemove);
      renderTimers();
    }
    const theme = event.target.closest("[data-theme]");
    if (theme) {
      app.settings.theme = theme.dataset.theme;
      applySettings(); saveLocalState();
    }
    const windowChoice = event.target.closest("[data-window]");
    if (windowChoice) {
      app.historyWindow = Number(windowChoice.dataset.window) || 900;
      $$(".window-choice").forEach((button) => button.classList.toggle("active", button === windowChoice));
      refreshTelemetryHistory();
    }
  });
  $("#cinema-toggle").addEventListener("click", () => document.documentElement.classList.toggle("cinema"));
  $("#fullscreen-toggle").addEventListener("click", toggleFullscreen);
  $("#refresh-systems").addEventListener("click", refreshSystemDetails);
  $("#diskmap-quickpicks").addEventListener("click", (event) => {
    const button = event.target.closest("[data-quickpick]");
    if (!button) return;
    const target = (app.diskmapKnownPaths || {})[button.dataset.quickpick];
    if (target) diskmapLoad(target);
    else toast("Path unavailable", "Could not resolve that shortcut yet — try again in a moment.", "error");
  });
  $("#diskmap-path-form").addEventListener("submit", (event) => {
    event.preventDefault();
    diskmapLoad($("#diskmap-path-input").value);
  });
  $("#diskmap-up").addEventListener("click", () => {
    if (app.diskmapData?.parent) diskmapLoad(app.diskmapData.parent);
  });
  $("#diskmap-breadcrumb").addEventListener("click", (event) => {
    const button = event.target.closest("[data-diskmap-path]");
    if (button) diskmapLoad(button.dataset.diskmapPath);
  });
  $("#diskmap-cells").addEventListener("click", (event) => {
    const cell = event.target.closest("[data-diskmap-cell]");
    if (!cell || cell.dataset.kind !== "folder" || !cell.dataset.path) return;
    diskmapLoad(cell.dataset.path);
  });
  $("#diskmap-cells").addEventListener("mouseover", (event) => {
    const cell = event.target.closest("[data-diskmap-cell]");
    if (!cell) return;
    const suffix = cell.dataset.path ? ` // ${cell.dataset.path}` : "";
    $("#diskmap-detail").innerHTML = `<b>${escapeHtml(cell.dataset.name)}</b> // ${formatBytes(Number(cell.dataset.bytes))}${escapeHtml(suffix)}`;
  });
  $("#refresh-briefing").addEventListener("click", refreshBriefing);
  $("#refresh-archive").addEventListener("click", refreshArchive);
  $("#add-project-button").addEventListener("click", () => $("#project-dialog").showModal());
  $("#add-project-empty").addEventListener("click", () => $("#project-dialog").showModal());
  $("#project-search").addEventListener("input", renderProjectsFiltered);
  $("#project-sort").addEventListener("change", renderProjectsFiltered);
  bindProjectDialog();
  $("#weather-enable-button").addEventListener("click", () => setWeather(true, $("#weather-location-input").value.trim()));
  $("#weather-disable-button").addEventListener("click", () => setWeather(false, null));
  $("#feed-add-button").addEventListener("click", addFeed);
  $("#timer-form").addEventListener("submit", startTimer);
  $("#ics-input").addEventListener("change", (event) => event.target.files?.[0] && importIcs(event.target.files[0]));
  $("#save-settings").addEventListener("click", () => {
    app.settings.callsign = $("#callsign-input").value.trim() || "OPERATOR";
    app.settings.reducedMotion = $("#reduced-motion").checked;
    app.settings.sound = $("#sound-enabled").checked;
    saveLocalState(); applySettings();
    toast("Interface settings saved", "Stored in this browser only.", "success");
  });
  $("#brand-core").addEventListener("click", () => { playTone(670, .08, .03); $("#visualizer-stage").classList.add("pulse"); setTimeout(() => $("#visualizer-stage").classList.remove("pulse"), 400); });
  document.addEventListener("keydown", (event) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName) && event.key !== "Escape") return;
    if (/^[1-8]$/.test(event.key)) switchView(["overview","systems","diskmap","operations","projects","briefing","archive","settings"][Number(event.key) - 1]);
    if (event.key.toLowerCase() === "h") document.documentElement.classList.toggle("cinema");
    if (event.key.toLowerCase() === "f") toggleFullscreen();
    if (event.key.toLowerCase() === "b") runBoot();
    if (event.key === "Escape" && $("#project-dialog").open) closeProjectDialog();
  });
}

const canvas = $("#core-canvas");
const ctx = canvas.getContext("2d");
let corePhase = 0;
let canvasW = 0;
let canvasH = 0;

function resizeCanvas() {
  const rect = canvas.getBoundingClientRect();
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.max(1, Math.floor(rect.width * dpr));
  canvas.height = Math.max(1, Math.floor(rect.height * dpr));
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  canvasW = rect.width; canvasH = rect.height;
}

const historyCanvas = $("#history-canvas");
const historyCtx = historyCanvas.getContext("2d");
let historyCanvasW = 0;
let historyCanvasH = 0;

function resizeHistoryCanvas() {
  const rect = historyCanvas.getBoundingClientRect();
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  historyCanvas.width = Math.max(1, Math.floor(rect.width * dpr));
  historyCanvas.height = Math.max(1, Math.floor(rect.height * dpr));
  historyCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  historyCanvasW = rect.width; historyCanvasH = rect.height;
  drawHistoryChart(app.historySamples);
}

function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

function drawCore() {
  const w = canvasW, h = canvasH;
  ctx.clearRect(0, 0, w, h);
  if (!w || !h) { requestAnimationFrame(drawCore); return; }
  const cx = w / 2, cy = h / 2;
  const radius = Math.min(w, h) * 0.29;
  const accent = cssVar("--accent") || "#69f4ff";
  const line = cssVar("--line-strong") || "rgba(105,244,255,.3)";
  const cpu = Number(app.system?.cpu_percent || 20) / 100;
  const mem = Number(app.system?.memory_percent || 30) / 100;

  ctx.save();
  ctx.translate(cx, cy);
  ctx.strokeStyle = line;
  ctx.lineWidth = 1;
  for (let ring = 0; ring < 5; ring++) {
    const r = radius * (0.62 + ring * 0.2);
    ctx.beginPath();
    ctx.setLineDash(ring % 2 ? [3, 8] : [1, 5]);
    ctx.arc(0, 0, r, corePhase * (ring % 2 ? -0.3 : 0.2), Math.PI * 2 + corePhase);
    ctx.stroke();
  }
  ctx.setLineDash([]);
  for (let i = 0; i < 36; i++) {
    const angle = i / 36 * Math.PI * 2 + corePhase * .07;
    const inner = radius * 1.55;
    const outer = inner + (i % 6 === 0 ? 20 : 8);
    ctx.globalAlpha = i % 6 === 0 ? .7 : .28;
    ctx.beginPath();
    ctx.moveTo(Math.cos(angle) * inner, Math.sin(angle) * inner);
    ctx.lineTo(Math.cos(angle) * outer, Math.sin(angle) * outer);
    ctx.strokeStyle = accent;
    ctx.stroke();
  }
  ctx.globalAlpha = 1;

  const nodes = 14;
  for (let i = 0; i < nodes; i++) {
    const angle = i / nodes * Math.PI * 2 + corePhase * (i % 2 ? .16 : -.11);
    const wave = Math.sin(corePhase * 1.7 + i) * 8;
    const r = radius * (1.15 + (i % 3) * .12) + wave;
    const x = Math.cos(angle) * r;
    const y = Math.sin(angle) * r;
    ctx.fillStyle = accent;
    ctx.globalAlpha = .34 + ((i / nodes + cpu + mem) % .6);
    ctx.beginPath(); ctx.arc(x, y, i % 4 === 0 ? 2.5 : 1.2, 0, Math.PI * 2); ctx.fill();
    if (i % 3 === 0) {
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(Math.cos(angle + .4) * radius * .85, Math.sin(angle + .4) * radius * .85); ctx.strokeStyle = line; ctx.stroke();
    }
  }
  ctx.globalAlpha = .18;
  ctx.strokeStyle = accent;
  const sweep = corePhase * .45;
  ctx.beginPath(); ctx.moveTo(0,0); ctx.lineTo(Math.cos(sweep) * radius * 1.6, Math.sin(sweep) * radius * 1.6); ctx.stroke();
  ctx.restore();
  corePhase += app.settings.reducedMotion ? .002 : .008 + cpu * .006;
  requestAnimationFrame(drawCore);
}

function initFps() {
  let frames = 0;
  let last = performance.now();
  function frame(now) {
    frames++;
    if (now - last >= 1000) { $("#fps").textContent = String(frames); frames = 0; last = now; }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}

async function initialize() {
  loadLocalState();
  bindEvents();
  updateClock(); setInterval(updateClock, 1000);
  renderTimers(); renderCalendar(); setInterval(tickTimers, 1000);
  resizeCanvas(); window.addEventListener("resize", resizeCanvas); requestAnimationFrame(drawCore); initFps();
  window.addEventListener("resize", () => { if (app.currentView === "systems") resizeHistoryCanvas(); });
  window.addEventListener("resize", () => { if (app.currentView === "diskmap" && app.diskmapData) renderDiskmapCells(); });

  try {
    const session = await apiGet("/api/session");
    app.token = session.token;
  } catch (error) {
    toast("ARES backend unavailable", "Run START_ARES.bat and reload this page.", "error", 8000);
  }

  await Promise.allSettled([
    pollSystem(),
    refreshBriefing(),
    refreshArchive(),
    apiGet("/api/actions").then((data) => renderActions(data.actions)),
    apiGet("/api/services").then(renderServices),
  ]);
  setInterval(pollSystem, 2200);
  setInterval(async () => {
    try { renderServices(await apiGet("/api/services")); } catch (_) {}
  }, 30000);
  setInterval(() => {
    if (app.currentView === "systems") refreshSystemDetails();
  }, 9000);
  setInterval(() => {
    if (["overview", "briefing"].includes(app.currentView)) refreshBriefing();
  }, 45000);
  runBoot();
}

initialize();
