let timetableData = { stops: [], trips: [] };
let selectedFrom = null;
let selectedTo = null;

const DAY_LABELS = {
  workday: "Dzień powszedni",
  saturday: "Sobota",
  sunday: "Niedziela i święta",
};

const FIXED_HOLIDAYS = new Set([
  "01-01", "01-06", "05-01", "05-03", "08-15",
  "11-01", "11-11", "12-25", "12-26",
]);

const fromInput = document.getElementById("fromInput");
const toInput = document.getElementById("toInput");
const fromSuggestions = document.getElementById("fromSuggestions");
const toSuggestions = document.getElementById("toSuggestions");
const dateInput = document.getElementById("dateInput");
const timeInput = document.getElementById("timeInput");
const resultsContainer = document.getElementById("results");
const metaBar = document.getElementById("metaBar");

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

function getEasterDate(year) {
  const a = year % 19;
  const b = Math.floor(year / 100);
  const c = year % 100;
  const d = Math.floor(b / 4);
  const e = b % 4;
  const f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4);
  const k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31);
  const day = ((h + l - 7 * m + 114) % 31) + 1;
  return new Date(year, month - 1, day);
}

function resolveDayType(dateStr) {
  const [y, m, d] = dateStr.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  const mmdd = `${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;

  const easter = getEasterDate(y);
  const easterMonday = new Date(easter);
  easterMonday.setDate(easter.getDate() + 1);
  const corpusChristi = new Date(easter);
  corpusChristi.setDate(easter.getDate() + 60);

  const isMovableHoliday =
    dt.toDateString() === easterMonday.toDateString() ||
    dt.toDateString() === corpusChristi.toDateString();

  if (dt.getDay() === 0 || FIXED_HOLIDAYS.has(mmdd) || isMovableHoliday) {
    return "sunday";
  }
  if (dt.getDay() === 6) return "saturday";
  return "workday";
}

function initDefaultDateTime() {
  const now = new Date();
  const yyyy = now.getFullYear();
  const mm = String(now.getMonth() + 1).padStart(2, "0");
  const dd = String(now.getDate()).padStart(2, "0");
  dateInput.value = `${yyyy}-${mm}-${dd}`;

  const hh = String(now.getHours()).padStart(2, "0");
  const min = String(now.getMinutes()).padStart(2, "0");
  timeInput.value = `${hh}:${min}`;
}

async function loadTimetable() {
  try {
    const res = await fetch("./timetable.json");
    if (!res.ok) throw new Error("Brak pliku timetable.json");
    timetableData = await res.json();
  } catch (err) {
    resultsContainer.innerHTML = `<div class="empty-msg">Nie udało się wczytać rozkładu jazdy.</div>`;
  }
}

function setupAutocomplete(inputEl, listEl, onSelect) {
  inputEl.addEventListener("input", () => {
    onSelect(null);
    const query = inputEl.value.trim().toLowerCase();
    if (!query) {
      listEl.style.display = "none";
      return;
    }

    const matches = timetableData.stops
      .filter((s) => s.name.toLowerCase().includes(query))
      .slice(0, 12);

    if (matches.length === 0) {
      listEl.style.display = "none";
      return;
    }

    listEl.innerHTML = matches
      .map((s) => `<div data-id="${s.id}" data-name="${escapeHtml(s.name)}">${escapeHtml(s.name)}</div>`)
      .join("");
    listEl.style.display = "block";
  });

  listEl.addEventListener("click", (e) => {
    const item = e.target.closest("div[data-id]");
    if (!item) return;
    const stop = { id: Number(item.dataset.id), name: item.dataset.name };
    inputEl.value = stop.name;
    onSelect(stop);
    listEl.style.display = "none";
  });
}

document.addEventListener("click", (e) => {
  if (!e.target.closest(".field-group")) {
    fromSuggestions.style.display = "none";
    toSuggestions.style.display = "none";
  }
});

document.getElementById("swapBtn").addEventListener("click", () => {
  [selectedFrom, selectedTo] = [selectedTo, selectedFrom];
  [fromInput.value, toInput.value] = [toInput.value, fromInput.value];
});

function resolveStopByName(inputEl, currentSelection) {
  if (currentSelection) return currentSelection;
  const typed = inputEl.value.trim().toLowerCase();
  return timetableData.stops.find((s) => s.name.toLowerCase() === typed) || null;
}

function searchConnections() {
  selectedFrom = resolveStopByName(fromInput, selectedFrom);
  selectedTo = resolveStopByName(toInput, selectedTo);

  if (!selectedFrom || !selectedTo) {
    resultsContainer.innerHTML = `<div class="empty-msg">Wybierz poprawny przystanek początkowy i końcowy z listy.</div>`;
    metaBar.style.display = "none";
    return;
  }

  if (selectedFrom.id === selectedTo.id) {
    resultsContainer.innerHTML = `<div class="empty-msg">Przystanek początkowy i końcowy muszą być różne.</div>`;
    metaBar.style.display = "none";
    return;
  }

  const dayType = resolveDayType(dateInput.value);
  const [h, m] = timeInput.value.split(":").map(Number);
  const afterMinutes = h * 60 + m;

  const matches = [];

  for (const trip of timetableData.trips) {
    if (trip.day !== dayType) continue;

    const fromIdx = trip.stops.findIndex((s) => s.id === selectedFrom.id);
    if (fromIdx === -1) continue;

    const toIdx = trip.stops.findIndex((s, idx) => idx > fromIdx && s.id === selectedTo.id);
    if (toIdx === -1) continue;

    const fromStop = trip.stops[fromIdx];
    const toStop = trip.stops[toIdx];

    if (fromStop.min < afterMinutes) continue;

    matches.push({
      line: trip.line,
      dir: trip.dir,
      sym: trip.sym,
      desc: trip.desc,
      fromName: selectedFrom.name,
      fromPole: fromStop.pole,
      depTime: fromStop.time,
      depMin: fromStop.min,
      toName: selectedTo.name,
      toPole: toStop.pole,
      arrTime: toStop.time,
      duration: (toStop.min - fromStop.min + 1440) % 1440,
      stopsCount: toIdx - fromIdx,
    });
  }

  matches.sort((a, b) => a.depMin - b.depMin);

  metaBar.style.display = "flex";
  metaBar.innerHTML = `
    <span>Rozkład: <strong>${DAY_LABELS[dayType]}</strong></span>
    <span>Znaleziono: <strong>${matches.length}</strong></span>
  `;

  if (matches.length === 0) {
    resultsContainer.innerHTML = `<div class="empty-msg">Brak bezpośrednich kursów po godzinie ${escapeHtml(timeInput.value)} w wybranym dniu.</div>`;
    return;
  }

  resultsContainer.innerHTML = matches
    .slice(0, 25)
    .map((c) => {
      const fromPole = c.fromPole ? ` (słupek ${escapeHtml(c.fromPole)})` : "";
      const toPole = c.toPole ? ` (słupek ${escapeHtml(c.toPole)})` : "";
      const variantHtml = c.sym
        ? `<div class="variant-tag">Wariant ${escapeHtml(c.sym)}${c.desc ? `: ${escapeHtml(c.desc)}` : ""}</div>`
        : "";

      return `
        <article class="conn-card">
          <div class="conn-top">
            <span class="line-badge">${escapeHtml(c.line)}</span>
            <span class="duration">Czas jazdy: ${c.duration} min (${c.stopsCount} przyst.)</span>
          </div>
          <div class="conn-times">
            <span>${escapeHtml(c.depTime)}</span>
            <span class="arrow">→</span>
            <span>${escapeHtml(c.arrTime)}</span>
          </div>
          <div class="conn-stops">
            <strong>Start:</strong> ${escapeHtml(c.fromName)}${fromPole}<br/>
            <strong>Koniec:</strong> ${escapeHtml(c.toName)}${toPole}<br/>
            <strong>Kierunek:</strong> ${escapeHtml(c.dir)}
          </div>
          ${variantHtml}
        </article>
      `;
    })
    .join("");
}

document.getElementById("searchBtn").addEventListener("click", searchConnections);
setupAutocomplete(fromInput, fromSuggestions, (stop) => (selectedFrom = stop));
setupAutocomplete(toInput, toSuggestions, (stop) => (selectedTo = stop));
initDefaultDateTime();
loadTimetable();