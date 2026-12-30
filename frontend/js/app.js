const grid = document.querySelector("#device-grid");
const emptyState = document.querySelector("#empty-state");
const dialog = document.querySelector("#add-dialog");
const form = document.querySelector("#add-form");
const formError = document.querySelector("#form-error");
const submitButton = document.querySelector("#submit-add");
const intervalForm = document.querySelector("#interval-form");
const pollIntervalInput = document.querySelector("#ping-interval-seconds");
const applyIntervalButton = document.querySelector("#apply-interval");
const intervalFeedback = document.querySelector("#interval-feedback");
const themeToggle = document.querySelector("#theme-toggle");
const themeToggleLabel = document.querySelector("#theme-toggle-label");
const THEME_STORAGE_KEY = "network-monitor-theme";
const fullscreenToggle = document.querySelector("#fullscreen-toggle");
const fullscreenToggleLabel = document.querySelector("#fullscreen-toggle-label");
let isSubmitting = false;
let isUpdatingPollInterval = false;
let isPollIntervalDirty = false;
const HIGH_LATENCY_THRESHOLD_MS = 100;
const knownDeviceStates = new Map();

function setTheme(theme) {
  const isDark = theme === "dark";
  document.body.dataset.theme = isDark ? "dark" : "light";
  themeToggle.setAttribute("aria-pressed", String(isDark));
  themeToggle.setAttribute("aria-label", `Aktifkan mode ${isDark ? "terang" : "gelap"}`);
  themeToggleLabel.textContent = `Mode ${isDark ? "terang" : "gelap"}`;
  document.querySelector('meta[name="theme-color"]').content = isDark ? "#0f1b2a" : "#f3f9fd";
}

setTheme(localStorage.getItem(THEME_STORAGE_KEY) === "dark" ? "dark" : "light");
themeToggle.addEventListener("click", () => {
  const theme = document.body.dataset.theme === "dark" ? "light" : "dark";
  setTheme(theme);
  localStorage.setItem(THEME_STORAGE_KEY, theme);
});

function updateFullscreenButton() {
  const isFullscreen = Boolean(document.fullscreenElement);
  const label = isFullscreen ? "Keluar layar penuh" : "Layar penuh";
  document.body.dataset.fullscreen = String(isFullscreen);
  fullscreenToggle.setAttribute("aria-pressed", String(isFullscreen));
  fullscreenToggle.setAttribute(
    "aria-label",
    isFullscreen ? "Keluar dari layar penuh" : "Aktifkan layar penuh",
  );
  fullscreenToggle.title = label;
  fullscreenToggleLabel.textContent = label;
}

async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) {
      await document.exitFullscreen();
    } else if (document.fullscreenEnabled && document.documentElement.requestFullscreen) {
      await document.documentElement.requestFullscreen();
    } else {
      throw new Error("Browser ini tidak mendukung mode layar penuh.");
    }
    updateFullscreenButton();
  } catch (error) {
    window.alert(error.message || "Mode layar penuh gagal diubah.");
  }
}

fullscreenToggle.addEventListener("click", toggleFullscreen);
document.addEventListener("fullscreenchange", updateFullscreenButton);
updateFullscreenButton();

const icons = {
  router: '<path d="M4 10h16v9H4zM8 10V6m8 4V6M7 14h.01M11 14h.01m2 0h.01M16 14h.01M9 19v2m6-2v2"/>',
  device: '<rect x="4" y="4" width="16" height="13" rx="2"/><path d="M8 21h8m-4-4v4m-4-9 2 2 4-4"/>',
};

function escapeXml(value) {
  return String(value).replace(/[<>&"']/g, (character) => ({
    "<": "&lt;",
    ">": "&gt;",
    "&": "&amp;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function formatMetric(value, digits = 1) {
  return Number.isFinite(value) ? Number(value).toFixed(digits) : "—";
}

function showNotification(type, title, message, device) {
  const stack = document.querySelector("#notification-stack");
  const card = document.createElement("article");
  card.className = `notification-card notification-${type}`;
  card.setAttribute("role", "status");

  const icon = document.createElement("span");
  icon.className = "notification-icon";
  icon.textContent = type === "recovered" ? "✓" : type === "offline" ? "!" : "↑";

  const content = document.createElement("div");
  const heading = document.createElement("h2");
  heading.className = "notification-title";
  heading.textContent = title;
  const detail = document.createElement("p");
  detail.className = "notification-message";
  detail.textContent = message;
  const deviceInfo = document.createElement("span");
  deviceInfo.className = "notification-device";
  const latency = Number.isFinite(device.latency_ms)
    ? ` · ${formatMetric(device.latency_ms)} ms`
    : "";
  deviceInfo.textContent = `${device.name} · ${device.ip}${latency}`;
  content.append(heading, detail, deviceInfo);

  const close = document.createElement("button");
  close.className = "notification-close";
  close.type = "button";
  close.setAttribute("aria-label", "Tutup notifikasi");
  close.textContent = "×";
  const remove = () => card.remove();
  close.addEventListener("click", remove);
  card.append(icon, content, close);
  stack.prepend(card);
  while (stack.children.length > 4) stack.lastElementChild.remove();
  window.setTimeout(remove, 8000);
}

function checkDeviceNotifications(devices) {
  const activeIds = new Set();
  devices.forEach((device) => {
    activeIds.add(device.id);
    const previous = knownDeviceStates.get(device.id);
    const offline = device.status === "offline";
    const highLatency = device.status === "online"
      && Number.isFinite(device.latency_ms)
      && device.latency_ms >= HIGH_LATENCY_THRESHOLD_MS;

    if (offline && (!previous || previous.status !== "offline")) {
      showNotification("offline", "Perangkat tidak merespons", "Ping gagal; perangkat terdeteksi offline.", device);
    } else if (highLatency && (!previous || !previous.highLatency)) {
      showNotification(
        "warning",
        "Latensi tinggi",
        `Latensi melewati ambang ${HIGH_LATENCY_THRESHOLD_MS} ms.`,
        device,
      );
    } else if (previous && previous.status === "offline" && device.status === "online" && !highLatency) {
      showNotification("recovered", "Koneksi pulih", "Perangkat kembali merespons ping.", device);
    } else if (previous && previous.highLatency && device.status === "online" && !highLatency) {
      showNotification("recovered", "Latensi kembali normal", "Respons perangkat sudah di bawah ambang.", device);
    }

    knownDeviceStates.set(device.id, { status: device.status, highLatency });
  });
  for (const deviceId of knownDeviceStates.keys()) {
    if (!activeIds.has(deviceId)) knownDeviceStates.delete(deviceId);
  }
}

function sparkline(history) {
  const samples = history.slice(-20);
  if (samples.length < 2) return "";
  const values = samples.map((sample) => sample.latency_ms);
  const valid = values.filter(Number.isFinite);
  if (!valid.length) return "";
  const min = Math.min(...valid);
  const max = Math.max(...valid);
  const range = max - min || 1;
  const points = values.map((value, index) => {
    const x = index * 64 / Math.max(values.length - 1, 1);
    const y = value === null ? 21 : 19 - ((value - min) / range) * 15;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const line = points.join(" ");
  const first = points[0].split(",")[0];
  const last = points[points.length - 1].split(",")[0];
  return `<svg class="sparkline" viewBox="0 0 64 22" aria-label="Grafik latensi singkat" role="img"><polyline points="${line}" fill="none" stroke="#49cf9f" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/><path d="M${first} 21 ${line.replaceAll(" ", " L")} L${last} 21 Z" fill="#49cf9f" fill-opacity=".08" stroke="none"/></svg>`;
}

function statusPresentation(status) {
  if (status === "online") return { label: "Online", className: "status-online" };
  if (status === "offline") return { label: "Offline", className: "status-offline" };
  return { label: "Memeriksa", className: "status-checking" };
}

function deviceCard(device) {
  const status = statusPresentation(device.status);
  const icon = /router|gateway|modem/i.test(device.name) ? icons.router : icons.device;
  const lastCheck = device.last_check
    ? new Date(device.last_check).toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit", second: "2-digit" })
    : "Menunggu ping pertama";
  const card = document.createElement("article");
  card.className = "device-card";
  card.innerHTML = `
    <div class="device-card-top">
      <div class="device-identity">
        <span class="device-icon"><svg viewBox="0 0 24 24" aria-hidden="true">${icon}</svg></span>
        <div><h3 class="device-name" title="${escapeXml(device.name)}">${escapeXml(device.name)}</h3><span class="device-ip">${escapeXml(device.ip)}</span></div>
      </div>
      <div class="device-actions"><span class="status-pill ${status.className}">${status.label}</span><button class="remove-button" type="button" aria-label="Hapus ${escapeXml(device.name)}" title="Hapus perangkat">×</button></div>
    </div>
    <div class="device-metrics">
      <div class="metric"><span class="metric-label">Latensi</span><span class="metric-value">${formatMetric(device.latency_ms)}<small>ms</small></span></div>
      <div class="metric"><span class="metric-label">Jitter</span><span class="metric-value">${formatMetric(device.jitter_ms)}<small>ms</small></span></div>
      <div class="metric"><span class="metric-label">Packet loss</span><span class="metric-value">${formatMetric(device.packet_loss_percent, 0)}<small>%</small></span></div>
    </div>
    <div class="device-card-bottom"><span>Ping terakhir · ${lastCheck}</span>${sparkline(device.history || [])}</div>`;
  card.querySelector(".remove-button").addEventListener("click", () => removeDevice(device.id));
  return card;
}

function renderTerminal(entries, deviceCount, pollIntervalSeconds) {
  const output = document.querySelector("#terminal-output");
  const status = document.querySelector("#terminal-status");
  const count = document.querySelector("#terminal-count");
  const rows = entries.slice(-18);
  output.replaceChildren();
  if (!rows.length) {
    const waiting = document.createElement("div");
    waiting.className = "terminal-empty";
    waiting.textContent = deviceCount
      ? "Menunggu hasil ping pertama..."
      : "Tambahkan perangkat untuk mulai menjalankan ping.";
    output.append(waiting);
  } else {
    rows.forEach((entry) => {
      const row = document.createElement("div");
      row.className = "terminal-entry";
      const time = document.createElement("span");
      time.className = "terminal-time";
      time.textContent = new Date(entry.time).toLocaleTimeString("id-ID", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
      const target = document.createElement("span");
      target.className = "terminal-target";
      target.textContent = `[${entry.device_name}]`;
      const command = document.createElement("code");
      command.className = "terminal-command";
      command.textContent = `$ ${entry.command}`;
      const result = document.createElement("span");
      result.className = `terminal-result ${entry.online ? "terminal-success" : "terminal-failure"}`;
      result.textContent = entry.result;
      row.append(time, target, command, result);
      output.append(row);
    });
    output.scrollTop = output.scrollHeight;
  }
  status.textContent = deviceCount
    ? `${deviceCount} target · interval ${pollIntervalSeconds} detik`
    : "Menunggu target";
  count.textContent = `${rows.length} baris terbaru`;
}

function render(devices, terminal, pollIntervalSeconds) {
  const online = devices.filter((device) => device.status === "online");
  const latencyValues = online.map((device) => device.latency_ms).filter(Number.isFinite);
  const lossValues = devices.map((device) => device.packet_loss_percent).filter(Number.isFinite);

  document.querySelector("#online-count").textContent = online.length;
  document.querySelector("#online-note").textContent = !devices.length
    ? "Belum ada perangkat ditambahkan"
    : online.length === devices.length
      ? "Semua perangkat terpantau"
      : `${devices.length - online.length} perangkat offline / memeriksa`;
  document.querySelector("#total-count").textContent = devices.length;
  document.querySelector("#avg-latency").textContent = latencyValues.length
    ? formatMetric(latencyValues.reduce((total, value) => total + value, 0) / latencyValues.length)
    : "—";
  document.querySelector("#avg-loss").textContent = lossValues.length
    ? formatMetric(lossValues.reduce((total, value) => total + value, 0) / lossValues.length, 0)
    : "—";
  document.querySelector("#device-count").textContent = devices.length;
  document.querySelector("#nav-count").textContent = devices.length;
  document.querySelector("#last-updated").textContent = `Diperbarui ${new Date().toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
  if (!isPollIntervalDirty && !isUpdatingPollInterval) {
    pollIntervalInput.value = pollIntervalSeconds;
  }
  document.querySelector("#footer-ping-interval").textContent = `${pollIntervalSeconds} detik`;
  grid.replaceChildren(...devices.map(deviceCard));
  emptyState.hidden = devices.length > 0;
  renderTerminal(terminal || [], devices.length, pollIntervalSeconds);
}

async function loadDevices() {
  try {
    const response = await fetch("/api/devices", { cache: "no-store" });
    if (response.status === 401) {
      window.location.replace("/login");
      return;
    }
    if (!response.ok) throw new Error("Gagal mengambil data perangkat.");
    const data = await response.json();
    checkDeviceNotifications(data.devices);
    render(data.devices, data.terminal, data.poll_interval_seconds);
  } catch (error) {
    document.querySelector("#last-updated").textContent = "Koneksi ke server terputus";
    console.error(error);
  }
}

function setIntervalFeedback(message, isError = false) {
  intervalFeedback.textContent = message;
  intervalFeedback.classList.toggle("interval-feedback-error", isError);
}

async function updatePollInterval(event) {
  event.preventDefault();
  if (isUpdatingPollInterval || !intervalForm.reportValidity()) return;

  isUpdatingPollInterval = true;
  applyIntervalButton.disabled = true;
  setIntervalFeedback("Menerapkan interval...");
  try {
    const response = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ poll_interval_seconds: Number(pollIntervalInput.value) }),
    });
    const data = await response.json();
    if (response.status === 401) {
      window.location.replace("/login");
      return;
    }
    if (!response.ok) throw new Error(data.error || "Interval ping gagal diubah.");
    pollIntervalInput.value = data.poll_interval_seconds;
    isPollIntervalDirty = false;
    setIntervalFeedback(`Interval diatur ke ${data.poll_interval_seconds} detik.`);
    await loadDevices();
  } catch (error) {
    setIntervalFeedback(error.message, true);
  } finally {
    isUpdatingPollInterval = false;
    applyIntervalButton.disabled = false;
  }
}

async function removeDevice(deviceId) {
  try {
    const response = await fetch(`/api/devices/${encodeURIComponent(deviceId)}`, { method: "DELETE" });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Perangkat gagal dihapus.");
    await loadDevices();
  } catch (error) {
    window.alert(error.message);
  }
}

function openDialog() {
  formError.textContent = "";
  dialog.showModal();
  document.querySelector("#device-name").focus();
}

document.querySelector("#open-add").addEventListener("click", openDialog);
document.querySelector("#empty-add").addEventListener("click", openDialog);
pollIntervalInput.addEventListener("input", () => {
  isPollIntervalDirty = true;
  setIntervalFeedback("");
});
intervalForm.addEventListener("submit", updatePollInterval);
document.querySelector("#close-add").addEventListener("click", () => dialog.close());
document.querySelector("#cancel-add").addEventListener("click", () => dialog.close());
document.querySelector("#logout-button").addEventListener("click", async () => {
  try {
    const response = await fetch("/api/logout", { method: "POST" });
    if (!response.ok) throw new Error("Gagal mengakhiri sesi.");
    window.location.replace("/login");
  } catch (error) {
    window.alert(error.message);
  }
});
dialog.addEventListener("click", (event) => {
  if (event.target === dialog) dialog.close();
});
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (isSubmitting) return;
  isSubmitting = true;
  submitButton.disabled = true;
  formError.textContent = "";
  const fields = new FormData(form);
  try {
    const response = await fetch("/api/devices", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: fields.get("name"), ip: fields.get("ip") }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Perangkat gagal ditambahkan.");
    form.reset();
    dialog.close();
    await loadDevices();
  } catch (error) {
    formError.textContent = error.message;
  } finally {
    isSubmitting = false;
    submitButton.disabled = false;
  }
});

loadDevices();
window.setInterval(loadDevices, 1000);
