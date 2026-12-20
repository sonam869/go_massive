/* Shared code for the three read-only pages.

   Everything comes from the API over HTTP: API_URL is injected by server.py
   into /config.js, so a fresh unzip can point the page at any API without a
   rebuild. No framework, no build step. */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const api = {
  base: (window.API_URL || "http://localhost:8000").replace(/\/+$/, ""),

  async get(path, query) {
    const url = new URL(this.base + path);
    for (const [key, value] of Object.entries(query || {})) {
      if (value !== undefined && value !== null && value !== "") {
        url.searchParams.set(key, value);
      }
    }
    const response = await fetch(url.toString(), { headers: { Accept: "application/json" } });
    let body = null;
    try {
      body = await response.json();
    } catch (error) {
      body = null;
    }
    if (!response.ok) {
      const detail = (body && (body.detail || body.error)) || response.statusText;
      throw new Error(`${path} returned HTTP ${response.status} (${detail})`);
    }
    return body;
  },
};

/* ------------------------------------------------------------------ format */

function pad(value) {
  return String(value).padStart(2, "0");
}

/** 2026-11-02T08:27:14Z -> 02 Nov 08:27:14Z (always UTC, like the API). */
function fmtInstant(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return (
    `${pad(date.getUTCDate())} ${MONTHS[date.getUTCMonth()]} ` +
    `${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}:${pad(date.getUTCSeconds())}Z`
  );
}

/** 13967 -> 13 967 Wh, with the kWh form for the driver's bill. */
function fmtWh(value) {
  if (value === null || value === undefined) return "—";
  const wh = Number(value).toLocaleString("en-US").replace(/,/g, " ");
  return `${wh} Wh`;
}

function fmtKwh(value) {
  if (value === null || value === undefined) return "—";
  return `${(Number(value) / 1000).toFixed(2)} kWh`;
}

/** "in_progress" -> "In progress", keeping the API's own status vocabulary. */
function statusLabel(status) {
  const text = String(status).replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** A status pill: colour plus a dot, never colour alone. */
function statusPill(status) {
  const span = document.createElement("span");
  span.className = `status status--${String(status).replace(/_/g, "-")}`;
  const dot = document.createElement("span");
  dot.className = "status__dot";
  dot.setAttribute("aria-hidden", "true");
  span.append(dot, document.createTextNode(statusLabel(status)));
  return span;
}

function cell(text, className) {
  const td = document.createElement("td");
  if (className) td.className = className;
  td.textContent = text;
  return td;
}

/* --------------------------------------------------------- chrome and state */

/** Remember the chosen instant so it survives a page change. */
const atStore = {
  get() {
    return sessionStorage.getItem("at") || "";
  },
  set(value) {
    if (value) sessionStorage.setItem("at", value);
    else sessionStorage.removeItem("at");
  },
};

function markCurrentNav() {
  const here = document.location.pathname.split("/").pop() || "index.html";
  for (const link of document.querySelectorAll(".nav a")) {
    if (link.getAttribute("href") === here) link.setAttribute("aria-current", "page");
  }
}

function showError(error) {
  const box = document.getElementById("error");
  if (!box) return;
  box.replaceChildren();
  const title = document.createElement("span");
  title.className = "error__title";
  title.textContent = "Could not reach the API";
  const detail = document.createElement("span");
  detail.className = "error__detail";
  detail.textContent = `${error.message} — is the API running on ${api.base}?`;
  box.append(title, detail);
  box.hidden = false;
}

function clearError() {
  const box = document.getElementById("error");
  if (box) box.hidden = true;
}

function setBusy(busy) {
  for (const button of document.querySelectorAll("#refresh, #use-latest")) {
    button.disabled = busy;
  }
}

/** The "as of" control and the Refresh button, shared by all three pages.

    Refresh always re-reads the input first: on the dashboard and the chargers
    page an edited instant must take effect on the click, and on the sessions
    page there is no input at all, only the button. */
function mountControls(onApply) {
  const input = document.getElementById("at");
  const latest = document.getElementById("use-latest");
  const hint = document.getElementById("at-hint");
  const refresh = document.getElementById("refresh");

  const updateHint = () => {
    if (!hint) return;
    hint.textContent = input && input.value.trim()
      ? "Any UTC offset is accepted."
      : "Blank means the latest event timestamp ingested.";
  };

  const apply = () => {
    if (input) atStore.set(input.value.trim());
    updateHint();
    onApply();
  };

  if (input) {
    input.value = atStore.get();
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") apply();
    });
  }

  if (latest) {
    latest.addEventListener("click", () => {
      if (input) input.value = "";
      apply();
    });
  }

  if (refresh) refresh.addEventListener("click", apply);

  updateHint();
  return apply;
}

/* ---------------------------------------------------------------- dashboard */

async function renderDashboard() {
  const [chargers, sessions] = await Promise.all([
    api.get("/chargers", { at: atStore.get() }),
    api.get("/sessions"),
  ]);

  const offline = chargers.chargers.filter((charger) => charger.status === "offline");
  const online = chargers.chargers.filter((charger) => charger.status === "online");

  const billable = sessions.sessions.filter((session) => session.status === "completed");
  const running = sessions.sessions.filter((session) => session.status === "in_progress");
  const missing = sessions.sessions.filter((session) => session.status === "missing_start");

  const sum = (rows) => rows.reduce((total, row) => total + (row.energy_wh || 0), 0);

  const strip = document.getElementById("annunciator");
  strip.classList.toggle("annunciator--clear", offline.length === 0);
  document.getElementById("offline-count").textContent = String(offline.length).padStart(2, "0");
  const list = document.getElementById("offline-ids");
  list.replaceChildren(...offline.map((charger) => {
    const item = document.createElement("li");
    item.textContent = charger.charger_id;
    return item;
  }));
  document.getElementById("annunciator-note").textContent = offline.length
    ? "No heartbeat for more than 300 s at this instant."
    : "Every charger has sent a heartbeat within 300 s of this instant.";

  const set = (id, value, note) => {
    document.getElementById(id).textContent = value;
    if (note) document.getElementById(`${id}-note`).textContent = note;
  };
  set("online-count", online.length, "Chargers with a heartbeat ≤ 300 s old");
  set("offline-total", offline.length, offline.length ? offline.map((c) => c.charger_id).join(", ") : "None silent");
  set("energy-completed", fmtKwh(sum(billable)), `${fmtWh(sum(billable))} · ${billable.length} completed sessions`);
  set("energy-progress", fmtKwh(sum(running)), `${fmtWh(sum(running))} · ${running.length} in-progress sessions`);
  set("missing-count", missing.length, "Left out of both energy totals");

  document.getElementById("as-of").textContent = chargers.at ? fmtInstant(chargers.at) : "no events ingested yet";
}

/* ----------------------------------------------------------------- chargers */

async function renderChargers() {
  const body = await api.get("/chargers", { at: atStore.get() });
  const onlyOffline = document.getElementById("only-offline").checked;
  const rows = (onlyOffline ? body.chargers.filter((c) => c.status === "offline") : body.chargers);

  const table = document.getElementById("chargers-body");
  table.replaceChildren(...rows.map((charger) => {
    const tr = document.createElement("tr");
    if (charger.status === "offline") tr.className = "is-offline";
    tr.append(cell(charger.charger_id, "cell-id"));

    const status = document.createElement("td");
    status.append(statusPill(charger.status));
    tr.append(status);

    tr.append(cell(fmtInstant(charger.last_heartbeat), charger.last_heartbeat ? "cell-id" : "cell-id cell-muted"));
    tr.append(cell(fmtInstant(charger.first_seen), "cell-id"));
    return tr;
  }));

  const offlineCount = body.chargers.filter((c) => c.status === "offline").length;
  document.getElementById("chargers-meta").textContent =
    `${body.chargers.length} chargers · ${offlineCount} offline · as of ${fmtInstant(body.at)}`;
  document.getElementById("chargers-empty").hidden = rows.length > 0;
}

/* ----------------------------------------------------------------- sessions */

async function renderSessions() {
  const body = await api.get("/sessions");
  const sessions = body.sessions;

  const table = document.getElementById("sessions-body");
  table.replaceChildren(...sessions.map((session) => {
    const tr = document.createElement("tr");
    if (session.status === "missing_start") tr.className = "is-offline";
    tr.append(cell(session.session_id, "cell-id"));
    tr.append(cell(session.charger_id, "cell-id"));

    const status = document.createElement("td");
    status.append(statusPill(session.status));
    tr.append(status);

    tr.append(cell(fmtWh(session.energy_wh), session.energy_wh === null ? "cell-num cell-muted" : "cell-num"));
    return tr;
  }));

  const total = (status) => sessions
    .filter((session) => session.status === status)
    .reduce((sum, session) => sum + (session.energy_wh || 0), 0);
  const count = (status) => sessions.filter((session) => session.status === status).length;

  document.getElementById("completed-total").textContent = fmtKwh(total("completed"));
  document.getElementById("completed-note").textContent = `${fmtWh(total("completed"))} · ${count("completed")} sessions`;
  document.getElementById("progress-total").textContent = fmtKwh(total("in_progress"));
  document.getElementById("progress-note").textContent = `${fmtWh(total("in_progress"))} · ${count("in_progress")} sessions`;
  document.getElementById("missing-total").textContent = String(count("missing_start"));
  document.getElementById("sessions-meta").textContent = `${sessions.length} sessions`;
  document.getElementById("sessions-empty").hidden = sessions.length > 0;
}

/* ------------------------------------------------------------------- boot */

const pages = {
  dashboard: renderDashboard,
  chargers: renderChargers,
  sessions: renderSessions,
};

async function load() {
  const page = document.body.dataset.page;
  const render = pages[page];
  if (!render) return;
  clearError();
  setBusy(true);
  try {
    await render();
  } catch (error) {
    showError(error);
  } finally {
    setBusy(false);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  markCurrentNav();
  // Pages with an "as of" control re-render when it is applied or refreshed.
  mountControls(load);
  load();
});
