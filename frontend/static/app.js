const numberFormat = new Intl.NumberFormat();
const dateFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const todayFormat = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" });

document.getElementById("current-date").textContent = todayFormat.format(new Date());
document.getElementById("refresh-button").addEventListener("click", loadDashboard);
document.getElementById("station-toggle").addEventListener("click", () => {
  document.getElementById("station-form").classList.toggle("hidden");
});
document.getElementById("station-form").addEventListener("submit", registerStation);
document.getElementById("inspection-form").addEventListener("submit", inspectImage);
document.getElementById("image-input").addEventListener("change", (event) => {
  const file = event.target.files[0];
  if (file) document.querySelector(".upload-zone strong").textContent = file.name;
});
window.addEventListener("resize", debounce(() => {
  if (window.dashboardData) drawSpcChart(window.dashboardData.spc);
}, 120));

loadDashboard();

async function loadDashboard() {
  try {
    const response = await fetch("/api/dashboard");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not load dashboard.");
    window.dashboardData = data;
    renderDashboard(data);
  } catch (error) {
    showToast(error.message);
  }
}

function renderDashboard(data) {
  const kpis = data.kpis;
  const total = kpis.total;
  const attention = kpis.rework + kpis.reject + kpis.manual_hold;
  const online = data.stations.filter((station) => station.status === "Normal").length;
  document.getElementById("kpi-total").textContent = numberFormat.format(total);
  document.getElementById("kpi-pass-rate").textContent = total ? `${Math.round(kpis.pass / total * 100)}%` : "—";
  document.getElementById("kpi-pass-count").textContent = numberFormat.format(kpis.pass);
  document.getElementById("kpi-attention").textContent = numberFormat.format(attention);
  document.getElementById("kpi-stations").textContent = `${online}/${data.stations.length}`;
  document.getElementById("kpi-station-caption").textContent = `${data.stations.length - online} require attention`;
  document.getElementById("demo-badge").classList.toggle("hidden", !data.recent_inspections.some((item) => item.source === "demo"));
  const classifierStatus = document.getElementById("classifier-status");
  const syntheticModel = data.model_metadata?.synthetic === true;
  classifierStatus.textContent = !data.model_loaded
    ? "MODEL REQUIRED"
    : syntheticModel ? "SYNTHETIC MODEL" : "MODEL READY";
  classifierStatus.classList.toggle("ready", data.model_loaded && !syntheticModel);
  classifierStatus.classList.toggle("experimental", data.model_loaded && syntheticModel);
  classifierStatus.classList.toggle("missing", !data.model_loaded);
  const modelNote = document.getElementById("model-note");
  modelNote.classList.toggle("model-unavailable", !data.model_loaded || syntheticModel);
  const validationAccuracy = Number(data.model_metadata?.validation_accuracy);
  const validationSummary = Number.isFinite(validationAccuracy)
    ? `Validation accuracy ${(validationAccuracy * 100).toFixed(1)}% applies only to that synthetic holdout.`
    : "No synthetic holdout accuracy is available.";
  modelNote.textContent = !data.model_loaded
    ? "No trained classifier is installed. Images can be recorded for manual review, but no defect class can be predicted until a model is trained with labeled images for Good, Scratch, Crack, Dent, and Stain."
    : syntheticModel
      ? `Experimental model trained on synthetic grayscale steel-like images. ${validationSummary} Rust→Stain and Hole→Dent are approximate label mappings; validate on real production images before relying on predictions.`
      : "A trained classifier is loaded. Predictions below 65% confidence are held for manual review.";

  renderStations(data.stations);
  renderBatches(data.spc);
  renderPareto(data.spc.pareto);
  renderInspections(data.recent_inspections);
  renderAlerts(data.alerts);
}

function renderStations(stations) {
  const body = document.getElementById("station-rows");
  const stationSelect = document.getElementById("inspection-station");
  if (!stations.length) {
    body.innerHTML = '<tr><td colspan="6" class="empty-state">No stations registered yet. Add a station to get started.</td></tr>';
    stationSelect.innerHTML = '<option value="">Register a station first</option>';
    return;
  }
  body.innerHTML = stations.map((station) => {
    const reading = station.latest_reading;
    const statusClass = `status-${station.status.toLowerCase()}`;
    return `<tr>
      <td><span class="station-cell"><span class="station-avatar">⌗</span>${escapeHtml(station.station_id)}</span></td>
      <td>${escapeHtml(station.line)}</td>
      <td>${reading ? `${reading.throughput_upm} <span class="subtle-tag">UPM</span>` : "—"}</td>
      <td>${reading ? `${reading.lux} lux` : "—"}</td>
      <td class="${reading && reading.camera_ok ? "camera-ok" : "camera-off"}">${reading ? (reading.camera_ok ? "● Online" : "● Offline") : "—"}</td>
      <td><span class="status-pill ${statusClass}">${escapeHtml(station.status)}</span></td>
    </tr>`;
  }).join("");
  stationSelect.innerHTML = stations.map((station) => `<option value="${escapeHtml(station.station_id)}">${escapeHtml(station.station_id)} · ${escapeHtml(station.line)}</option>`).join("");
}

function renderBatches(spc) {
  document.getElementById("spc-center").textContent = `Center line ${(spc.center_line * 100).toFixed(1)}%`;
  drawSpcChart(spc);
}

function drawSpcChart(spc) {
  const canvas = document.getElementById("spc-chart");
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.floor(rect.width * ratio);
  canvas.height = Math.floor(rect.height * ratio);
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const width = rect.width;
  const height = rect.height;
  const points = [...(spc.points || [])].reverse();
  const pad = { left: 30, right: 8, top: 14, bottom: 21 };
  const plotWidth = width - pad.left - pad.right;
  const plotHeight = height - pad.top - pad.bottom;
  const maxValue = Math.max(0.2, ...points.map((point) => point.ucl), ...points.map((point) => point.defect_fraction)) * 1.14;
  ctx.clearRect(0, 0, width, height);
  ctx.font = "8px DM Sans, sans-serif";
  ctx.textBaseline = "middle";
  for (let tick = 0; tick <= 4; tick += 1) {
    const y = pad.top + (plotHeight * tick / 4);
    ctx.strokeStyle = "#26332d";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(width - pad.right, y);
    ctx.stroke();
    ctx.fillStyle = "#718078";
    ctx.textAlign = "right";
    ctx.fillText(`${Math.round(maxValue * (1 - tick / 4) * 100)}%`, pad.left - 7, y);
  }
  if (!points.length) {
    ctx.fillStyle = "#829188";
    ctx.textAlign = "center";
    ctx.fillText("No completed batches to chart", width / 2, height / 2);
    return;
  }
  const x = (index) => pad.left + (points.length === 1 ? plotWidth / 2 : index * plotWidth / (points.length - 1));
  const y = (value) => pad.top + plotHeight * (1 - value / maxValue);
  [
    { field: "ucl", color: "#c69f5e", dash: [4, 4] },
    { field: "center_line", color: "#65766b", dash: [2, 4] },
    { field: "lcl", color: "#c69f5e", dash: [4, 4] },
  ].forEach((line) => {
    ctx.setLineDash(line.dash);
    ctx.strokeStyle = line.color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    points.forEach((point, index) => {
      if (index === 0) ctx.moveTo(x(index), y(point[line.field]));
      else ctx.lineTo(x(index), y(point[line.field]));
    });
    ctx.stroke();
  });
  ctx.setLineDash([]);
  ctx.strokeStyle = "#81e0a7";
  ctx.lineWidth = 2;
  ctx.beginPath();
  points.forEach((point, index) => {
    if (index === 0) ctx.moveTo(x(index), y(point.defect_fraction));
    else ctx.lineTo(x(index), y(point.defect_fraction));
  });
  ctx.stroke();
  const labelStep = Math.max(1, Math.ceil(points.length / 8));
  points.forEach((point, index) => {
    ctx.beginPath();
    ctx.fillStyle = point.out_of_control ? "#f08e86" : "#81e0a7";
    ctx.arc(x(index), y(point.defect_fraction), point.out_of_control ? 3.5 : 2.5, 0, Math.PI * 2);
    ctx.fill();
    if (index % labelStep === 0 || index === points.length - 1) {
      ctx.fillStyle = "#718078";
      ctx.textAlign = "center";
      ctx.fillText(point.batch_code.slice(-2), x(index), height - 8);
    }
  });
}

function renderPareto(items) {
  const container = document.getElementById("pareto-list");
  if (!items.length) {
    container.innerHTML = '<div class="empty-state">No defect data yet.</div>';
    return;
  }
  const max = Math.max(...items.map((item) => item.count));
  container.innerHTML = items.map((item) => `
    <div class="pareto-item">
      <span>${escapeHtml(item.defect_class)}</span>
      <span class="pareto-track"><span class="pareto-fill" style="display:block;width:${Math.round(item.count / max * 100)}%"></span></span>
      <span class="pareto-count">${item.count}</span>
    </div>`).join("");
}

function renderInspections(items) {
  const container = document.getElementById("inspection-list");
  if (!items.length) {
    container.innerHTML = '<div class="empty-state">No inspections recorded yet.</div>';
    return;
  }
  container.innerHTML = items.map((item) => {
    const tone = item.disposition === "Reject" ? "reject" : item.disposition === "Rework" ? "rework" : "";
    const hasPrediction = item.predicted_class !== "Uncertain";
    return `<div class="activity-row">
      <span class="activity-symbol ${tone}">${item.disposition === "Reject" ? "!" : item.disposition === "Rework" ? "↗" : "✓"}</span>
      <span class="activity-main"><strong>${hasPrediction ? escapeHtml(item.predicted_class) : "No prediction"} · ${escapeHtml(item.disposition)}</strong><small>${escapeHtml(item.station_id)}${item.batch_code ? ` · ${escapeHtml(item.batch_code)}` : ""}</small></span>
      <span class="activity-confidence">${hasPrediction ? `${Math.round(item.confidence * 100)}%` : "—"}</span>
      <span class="activity-time">${formatTime(item.created_at)}</span>
    </div>`;
  }).join("");
}

function renderAlerts(items) {
  document.getElementById("alert-count").textContent = items.length;
  const container = document.getElementById("alert-list");
  if (!items.length) {
    container.innerHTML = '<div class="empty-state">No station alerts. Everything is looking good.</div>';
    return;
  }
  container.innerHTML = items.map((item) => `
    <div class="alert-row">
      <span class="alert-dot ${item.severity === "Critical" ? "critical" : ""}"></span>
      <span class="alert-copy"><strong>${escapeHtml(item.message)}</strong><small>${escapeHtml(item.station_id || "System")} · ${escapeHtml(item.category.replaceAll("_", " "))}</small></span>
      <span class="alert-time">${formatTime(item.created_at)}</span>
    </div>`).join("");
}

async function registerStation(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const payload = Object.fromEntries(new FormData(form).entries());
  payload.rated_throughput_upm = Number(payload.rated_throughput_upm);
  try {
    const response = await fetch("/api/stations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Station registration failed.");
    form.reset();
    form.classList.add("hidden");
    await loadDashboard();
    showToast(`Station ${result.station_id} registered.`);
  } catch (error) {
    showToast(error.message);
  }
}

async function inspectImage(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const file = document.getElementById("image-input").files[0];
  if (!file) return;
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  submit.textContent = "Inspecting…";
  try {
    const response = await fetch("/api/inspect", { method: "POST", body: new FormData(form) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Inspection failed.");
    const panel = document.getElementById("inspection-result");
    panel.classList.remove("hidden");
    const reviewMessages = {
      classifier_unavailable: "No trained classifier is loaded, so no class prediction was made. Train a model with labeled images before using automatic classification.",
      image_quality_failed: "The image did not pass the quality gate, so classification was not attempted.",
      low_confidence: `Model confidence is below the ${Math.round(result.confidence_threshold * 100)}% review threshold.`,
      unsupported_class: "The classifier returned a class that is not supported for disposition.",
    };
    const reason = result.manual_review_reason;
    const title = result.manual_review
      ? `${reason === "classifier_unavailable" ? "Classifier unavailable" : "Manual review required"} · ${escapeHtml(result.disposition)}`
      : `${escapeHtml(result.predicted_class)} · ${escapeHtml(result.disposition)}`;
    const confidence = reason === "classifier_unavailable" || reason === "image_quality_failed"
      ? "No confidence score available."
      : `Confidence ${Math.round(result.confidence * 100)}%.`;
    const prediction = reason === "low_confidence" || reason === "unsupported_class"
      ? `Model prediction: ${escapeHtml(result.predicted_class)}. `
      : "";
    const quality = result.quality.accepted ? "Image quality accepted." : "Image quality gate failed.";
    const modelWarning = result.model_metadata?.synthetic
      ? " Synthetic-data prototype only; this score is not calibrated for real production images."
      : "";
    panel.innerHTML = `<strong>${title}</strong><p>${quality} ${prediction}${confidence} ${escapeHtml(reviewMessages[reason] || "")}${escapeHtml(modelWarning)}</p>`;
    await loadDashboard();
  } catch (error) {
    showToast(error.message);
  } finally {
    submit.disabled = false;
    submit.innerHTML = 'Run inspection <span>→</span>';
  }
}

function formatTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : dateFormat.format(date);
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

let toastTimer;
function showToast(message) {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.add("hidden"), 3600);
}

function debounce(callback, delay) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => callback(...args), delay);
  };
}
