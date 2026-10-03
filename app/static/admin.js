const adminState = {
  pin: sessionStorage.getItem("kidPortalAdminPin") || "",
  config: null,
  activeTab: localStorage.getItem("kidPortalAdminTab") || "overview",
  keyboardInput: null,
  keyboardMode: "text",
  keyboardLanguage: "en",
};

const isKioskAdmin = window.location.port === "8080" || new URLSearchParams(window.location.search).get("source") === "kiosk";
const adminKeyboardLayouts = {
  text: {
    en: [
      ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
      ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
      ["a", "s", "d", "f", "g", "h", "j", "k", "l"],
      ["z", "x", "c", "v", "b", "n", "m"],
      ["RU", "Back", "Space", "Clear", "Hide", "Enter"],
    ],
    ru: [
      ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
      ["й", "ц", "у", "к", "е", "н", "г", "ш", "щ", "з"],
      ["ф", "ы", "в", "а", "п", "р", "о", "л", "д"],
      ["я", "ч", "с", "м", "и", "т", "ь", "б", "ю"],
      ["EN", "Back", "Space", "Clear", "Hide", "Enter"],
    ],
  },
  numeric: [
    ["1", "2", "3"],
    ["4", "5", "6"],
    ["7", "8", "9"],
    ["Clear", "0", "Back"],
    ["Hide", "Enter"],
  ],
};

const loginCard = document.querySelector("#login-card");
const adminPanel = document.querySelector("#admin-panel");
const loginStatus = document.querySelector("#login-status");
const saveStatus = document.querySelector("#save-status");
const signOutButton = document.querySelector("#sign-out-admin");
const saveBar = document.querySelector(".save-bar");
const saveButton = document.querySelector("#save-config");
const kioskHomeLink = document.querySelector("#kiosk-home-link");
const adminPageTitle = document.querySelector("#admin-page-title");
const configTabs = new Set(["security", "playback", "youtube", "websites"]);
let softwareUpdatePollTimer = null;

kioskHomeLink.hidden = !isKioskAdmin;
adminPageTitle.textContent = isKioskAdmin ? "Settings" : "Admin";

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "\"": "&quot;",
    "'": "&#039;",
  }[char]));
}

async function postJson(url, payload, method = "POST") {
  const response = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    let detail = `${url} failed: ${response.status}`;
    try {
      detail = (await response.json()).detail || detail;
    } catch (error) {
      detail = `${url} failed: ${response.status}`;
    }
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

async function loadAdminState() {
  const data = await postJson("/api/admin/state", { pin: adminState.pin });
  adminState.config = data.config;
  renderState(data);
  const softwareStatus = await loadSoftwareUpdateStatus({ silent: true });
  if (softwareStatus?.running) {
    startSoftwareUpdatePolling();
  }
  loginCard.hidden = true;
  adminPanel.hidden = false;
  signOutButton.hidden = false;
  sessionStorage.setItem("kidPortalAdminPin", adminState.pin);
  loadWifiStatus({ silent: true });
}

function renderState(data) {
  document.querySelector("#host-name").textContent = data.network.hostname || "Portal";
  document.querySelector("#youtube-mode").textContent = data.youtube.mode || "unknown";
  document.querySelector("#youtube-source").textContent = data.youtube.configured ? "API key configured" : "Demo mode";
  renderYouTubeKeyStatus(data.youtube);
  document.querySelector("#daily-limit").textContent = data.config.limits.daily_minutes;
  document.querySelector("#unrestricted-minutes").textContent = data.config.parent.default_unrestricted_minutes;
  const usedMinutes = Math.floor((data.usage?.used_seconds || 0) / 60);
  const remainingMinutes = Math.ceil((data.usage?.remaining_seconds || 0) / 60);
  document.querySelector("#viewing-used").textContent = `${usedMinutes} min`;
  document.querySelector("#viewing-remaining").textContent = `${remainingMinutes} min remaining`;
  renderNetwork(data.network);
  renderNetworkAccess(data.network_access, data.network);
  renderZeroTier(data.zerotier);
  renderStorage(data.storage);
  renderMonitoring(data.monitoring);
  renderHistory(data.history);
  renderApprovalLog(data.approvals || []);
  renderBlockedLog(data.blocked || []);
  renderFilterInsights(data.filter_insights || {});
  renderSettings();
  renderSites();
  renderConfigList("allowed_keywords", "#allowed-keywords");
  renderConfigList("blocked_keywords", "#blocked-keywords");
  renderConfigList("approval_keywords", "#approval-keywords");
  renderConfigList("allowed_channels", "#allowed-channels");
  renderConfigList("blocked_channels", "#blocked-channels");
  renderConfigList("blocked_categories", "#blocked-categories");
  activateTab(adminState.activeTab);
}

function renderYouTubeKeyStatus(youtube) {
  const status = document.querySelector("#youtube-key-status");
  const source = document.querySelector("#youtube-key-source");
  if (!status || !source) return;
  status.textContent = youtube.configured ? "configured" : "not configured";
  source.textContent = youtube.configured ? youtube.source : "Demo mode";
}

function activateTab(tabName) {
  const target = document.querySelector(`[data-tab-panel="${tabName}"]`) ? tabName : "overview";
  adminState.activeTab = target;
  localStorage.setItem("kidPortalAdminTab", target);
  document.querySelectorAll("[data-tab-target]").forEach((button) => {
    const active = button.dataset.tabTarget === target;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-selected", active ? "true" : "false");
  });
  document.querySelectorAll("[data-tab-panel]").forEach((panel) => {
    const active = panel.dataset.tabPanel === target;
    panel.hidden = !active;
    panel.classList.toggle("is-active", active);
  });
  if (saveButton && saveBar) {
    const saveable = configTabs.has(target);
    saveButton.hidden = !saveable;
    saveBar.hidden = target === "overview";
  }
  if (target === "network" && adminState.pin) loadWifiStatus({ silent: true });
}

function renderNetworkAccess(networkAccess, network = null) {
  const toggle = document.querySelector("#content-lan-toggle");
  if (!toggle) return;
  toggle.checked = Boolean(networkAccess?.content_lan_enabled);
  const contentLink = document.querySelector("#content-lan-url");
  const firstAddress = network?.addresses?.[0];
  if (!contentLink || !firstAddress) return;
  contentLink.href = firstAddress.portal_url;
  contentLink.textContent = firstAddress.portal_url;
}

function renderNetwork(network) {
  const list = document.querySelector("#network-list");
  list.innerHTML = "";
  if (!network.addresses?.length) {
    list.innerHTML = '<p class="empty">No LAN address detected.</p>';
    return;
  }
  network.addresses.forEach((item) => {
    const adminUrl = `http://${item.address}/`;
    const card = document.createElement("article");
    card.className = "network-card";
    card.innerHTML = `
      <strong>${escapeHtml(item.address)}</strong>
      <a href="${escapeHtml(adminUrl)}" target="_blank" rel="noreferrer">${escapeHtml(adminUrl)}</a>
      <code>${escapeHtml(item.ssh_target)}</code>
    `;
    list.appendChild(card);
  });
}

function setWifiConnectionStatus(status) {
  const badge = document.querySelector("#wifi-connection-status");
  if (!badge) return;
  const connected = Boolean(status?.connection) || String(status?.state || "").toLowerCase().includes("(connected)");
  badge.textContent = connected ? status.connection || "Connected" : "Not connected";
  badge.classList.toggle("is-online", connected);
  badge.classList.toggle("is-offline", !connected);
}

async function loadWifiStatus({ silent = false } = {}) {
  const message = document.querySelector("#wifi-status");
  if (!silent) message.textContent = "Checking Wi-Fi...";
  try {
    const status = await postJson("/api/parent/wifi/status", { pin: adminState.pin });
    setWifiConnectionStatus(status);
    if (!silent) message.textContent = status.connection ? `Connected to ${status.connection}.` : "Wi-Fi is not connected.";
    return status;
  } catch (error) {
    setWifiConnectionStatus(null);
    if (!silent) message.textContent = error.message || "Wi-Fi status unavailable.";
    return null;
  }
}

function renderWifiNetworks(networks) {
  const list = document.querySelector("#wifi-list");
  list.innerHTML = "";
  if (!networks.length) {
    list.innerHTML = '<p class="empty">No Wi-Fi networks found.</p>';
    return;
  }
  networks.forEach((network) => {
    const signal = Math.max(0, Math.min(100, Number(network.signal) || 0));
    const button = document.createElement("button");
    button.type = "button";
    button.className = `wifi-network-option${network.connected ? " is-connected" : ""}`;
    button.dataset.wifiSsid = network.ssid;
    button.dataset.wifiOpen = String(!network.security || network.security === "Open");
    button.innerHTML = `
      <span class="wifi-network-title">
        <strong>${escapeHtml(network.ssid)}</strong>
        ${network.connected ? '<span class="network-state">Connected</span>' : ""}
      </span>
      <span class="wifi-network-meta">
        <span>${escapeHtml(network.security || "Open")}</span>
        <span class="wifi-signal" aria-label="Signal ${signal}%"><span style="width: ${signal}%"></span></span>
        <span>${signal}%</span>
      </span>
    `;
    list.appendChild(button);
  });
}

async function scanWifi() {
  const button = document.querySelector("#scan-wifi");
  const message = document.querySelector("#wifi-status");
  button.disabled = true;
  message.textContent = "Scanning for Wi-Fi networks...";
  try {
    const data = await postJson("/api/parent/wifi/scan", { pin: adminState.pin });
    renderWifiNetworks(data.networks || []);
    message.textContent = `${data.networks?.length || 0} network${data.networks?.length === 1 ? "" : "s"} found.`;
    await loadWifiStatus({ silent: true });
  } catch (error) {
    message.textContent = error.message || "Wi-Fi scan failed.";
  } finally {
    button.disabled = false;
  }
}

function selectWifiNetwork(button) {
  document.querySelectorAll(".wifi-network-option").forEach((item) => item.classList.remove("is-selected"));
  button.classList.add("is-selected");
  document.querySelector("#wifi-ssid").value = button.dataset.wifiSsid || "";
  const password = document.querySelector("#wifi-password");
  password.value = "";
  if (button.dataset.wifiOpen === "true") {
    document.querySelector("#wifi-form button[type='submit']").focus();
  } else {
    password.focus();
  }
}

async function connectWifi(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const message = document.querySelector("#wifi-status");
  const ssid = document.querySelector("#wifi-ssid").value.trim();
  const passwordInput = document.querySelector("#wifi-password");
  if (!ssid) {
    message.textContent = "Choose a network or enter its SSID.";
    return;
  }
  Array.from(form.elements).forEach((element) => { element.disabled = true; });
  message.textContent = `Connecting to ${ssid}...`;
  try {
    const result = await postJson("/api/parent/wifi/connect", {
      pin: adminState.pin,
      ssid,
      password: passwordInput.value || null,
    });
    passwordInput.value = "";
    message.textContent = result.message || "Connection requested. This page may disconnect while the Pi changes networks.";
    await loadWifiStatus({ silent: true });
  } catch (error) {
    passwordInput.value = "";
    message.textContent = error.message || "Connection requested. Reopen the admin page on the Pi's new address.";
  } finally {
    Array.from(form.elements).forEach((element) => { element.disabled = false; });
  }
}

function renderZeroTier(zerotier) {
  const status = document.querySelector("#zerotier-connection-status");
  const summary = document.querySelector("#zerotier-summary");
  const networks = document.querySelector("#zerotier-networks");
  const error = document.querySelector("#zerotier-error");
  if (!status || !summary || !networks || !error) return;

  const connected = Boolean(zerotier?.service_active && zerotier?.online);
  status.textContent = connected ? "Online" : zerotier?.installed ? "Offline" : "Not installed";
  status.classList.toggle("is-online", connected);
  status.classList.toggle("is-offline", !connected);

  const serviceLabel = zerotier?.service_active ? "Active" : "Inactive";
  summary.innerHTML = `
    <div><dt>Service</dt><dd>${escapeHtml(serviceLabel)}</dd></div>
    <div><dt>Node ID</dt><dd><code>${escapeHtml(zerotier?.node_id || "-")}</code></dd></div>
    <div><dt>Version</dt><dd>${escapeHtml(zerotier?.version || "-")}</dd></div>
    <div><dt>Networks</dt><dd>${escapeHtml(String(zerotier?.networks?.length || 0))}</dd></div>
  `;

  networks.innerHTML = "";
  if (!zerotier?.networks?.length) {
    networks.innerHTML = '<p class="empty">No joined ZeroTier networks.</p>';
  } else {
    zerotier.networks.forEach((network) => {
      const card = document.createElement("article");
      card.className = "zerotier-network-row";
      const addresses = network.assigned_addresses?.length
        ? network.assigned_addresses.join(", ")
        : "No assigned IP";
      card.innerHTML = `
        <div class="zerotier-network-title">
          <strong>${escapeHtml(network.name || "Unnamed network")}</strong>
          <span class="network-state">${escapeHtml(network.status || "UNKNOWN")}</span>
        </div>
        <dl>
          <div><dt>IP</dt><dd><code>${escapeHtml(addresses)}</code></dd></div>
          <div><dt>Interface</dt><dd><code>${escapeHtml(network.interface || "-")}</code></dd></div>
          <div><dt>Network ID</dt><dd><code>${escapeHtml(network.network_id || "-")}</code></dd></div>
          <div><dt>Type</dt><dd>${escapeHtml(network.network_type || "-")}</dd></div>
        </dl>
      `;
      networks.appendChild(card);
    });
  }

  error.hidden = !zerotier?.error;
  error.textContent = zerotier?.error || "";
}

function renderStorage(storage) {
  const list = document.querySelector("#storage-list");
  if (!storage) {
    list.innerHTML = '<p class="empty">Storage unavailable.</p>';
    return;
  }
  list.innerHTML = `
    <article class="stat-card">
      <span>Free</span>
      <strong>${escapeHtml(formatBytes(storage.free_bytes))}</strong>
      <small>${escapeHtml(storage.path)}</small>
    </article>
    <article class="stat-card">
      <span>Used</span>
      <strong>${escapeHtml(String(storage.percent_used))}%</strong>
      <small>${escapeHtml(formatBytes(storage.used_bytes))}</small>
    </article>
  `;
}

function renderMonitoring(monitoring) {
  const list = document.querySelector("#monitoring-list");
  if (!monitoring) {
    list.innerHTML = '<p class="empty">Monitoring unavailable.</p>';
    return;
  }
  const temperature = Number.isFinite(monitoring.temperature_c)
    ? `${monitoring.temperature_c.toFixed(1)} C`
    : "n/a";
  const gpuRender = Number.isFinite(monitoring.gpu_render_percent)
    ? `${monitoring.gpu_render_percent.toFixed(1)}%`
    : "n/a";
  const throttled = monitoring.throttled_state || "n/a";
  const processRows = monitoring.top_processes?.length
    ? monitoring.top_processes.map((process) => `
    <article class="process-card">
      <strong title="${escapeHtml(process.args)}">${escapeHtml(process.command)}</strong>
      <span>${escapeHtml(process.cpu_percent.toFixed(1))}% CPU</span>
      <span>${escapeHtml(process.memory_percent.toFixed(1))}% RAM</span>
    </article>
  `).join("")
    : '<p class="empty">Process list unavailable.</p>';
  list.innerHTML = `
    <section class="monitoring-metrics">
      <article class="stat-card">
        <span>Temperature</span>
        <strong>${escapeHtml(temperature)}</strong>
        <small>CPU / SoC</small>
      </article>
      <article class="stat-card">
        <span>Throttling</span>
        <strong>${escapeHtml(throttled)}</strong>
        <small>0x0 is healthy</small>
      </article>
      <article class="stat-card">
        <span>GPU render</span>
        <strong>${escapeHtml(gpuRender)}</strong>
        <small>V3D busy</small>
      </article>
    </section>
    ${processRows}
  `;
}

function renderSettings() {
  document.querySelector("#daily-minutes").value = adminState.config.limits.daily_minutes;
  document.querySelector("#unrestricted-minutes-input").value = adminState.config.parent.default_unrestricted_minutes;
  document.querySelector("#max-duration-seconds").value = adminState.config.filtering.max_duration_seconds || "";
  document.querySelector("#short-video-max-seconds").value = adminState.config.filtering.short_video_max_seconds || "";
  document.querySelector("#short-video-decision").value = adminState.config.filtering.short_video_decision || "REQUIRE_PARENT_APPROVAL";
  document.querySelector("#youtube-max-results").value = adminState.config.youtube.max_results;
  document.querySelector("#youtube-safe-search").value = adminState.config.youtube.safe_search;
  document.querySelector("#youtube-region-code").value = adminState.config.youtube.region_code;
  document.querySelector("#default-decision").value = adminState.config.filtering.default_decision || "REQUIRE_PARENT_APPROVAL";
  document.querySelector("#display-mode").value = adminState.config.display?.mode || "1080p";
  document.querySelector("#parent-pin").value = "";
  document.querySelector("#view-pin").value = "";
  document.querySelector("#remote-pin").value = "";
}

function renderHistory(items) {
  const list = document.querySelector("#history-list");
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = '<p class="empty">No searches yet.</p>';
    return;
  }
  items.forEach((item) => {
    const card = document.createElement("article");
    card.className = "history-card";
    card.innerHTML = `
      <strong>${escapeHtml(item.query)}</strong>
      <span>${escapeHtml(item.mode)} - ${item.result_count} results</span>
    `;
    list.appendChild(card);
  });
}

function renderApprovalLog(items) {
  const list = document.querySelector("#approval-log-list");
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = '<p class="empty">No approved videos yet.</p>';
    return;
  }
  items.forEach((item) => {
    const card = document.createElement("article");
    card.className = "history-card";
    const reasons = item.reasons?.length ? item.reasons.join(", ") : "no filter reasons";
    card.innerHTML = `
      <strong>${escapeHtml(item.title || item.video_id)}</strong>
      <span>${escapeHtml(item.channel_title || item.channel_id || "unknown channel")} - ${escapeHtml(item.decision)} - ${escapeHtml(reasons)}</span>
      <span>${escapeHtml(formatDateTime(item.approved_at))}</span>
    `;
    list.appendChild(card);
  });
}

function renderBlockedLog(items) {
  const list = document.querySelector("#blocked-log-list");
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = '<p class="empty">No blocked videos yet.</p>';
    return;
  }
  items.forEach((item) => {
    const card = document.createElement("article");
    card.className = "history-card";
    const reasons = item.reasons?.length ? item.reasons.join(", ") : "no filter reasons";
    card.innerHTML = `
      <strong>${escapeHtml(item.title || item.video_id)}</strong>
      <span>${escapeHtml(item.channel_title || item.channel_id || "unknown channel")} - ${escapeHtml(reasons)}</span>
      <span>${escapeHtml(formatDateTime(item.blocked_at))}</span>
    `;
    list.appendChild(card);
  });
}

function renderFilterInsights(insights) {
  renderInsightList("#filter-gap-list", insights.gaps || [], "No default-allow gaps yet.");
  renderInsightList("#filter-approval-insight-list", insights.approvals || [], "No repeated approval requests yet.");
}

function renderInsightList(selector, items, emptyText) {
  const list = document.querySelector(selector);
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = `<p class="empty">${escapeHtml(emptyText)}</p>`;
    return;
  }
  items.forEach((item) => {
    const card = document.createElement("article");
    card.className = "history-card";
    card.innerHTML = `
      <strong>${escapeHtml(item.title)}</strong>
      <span>${escapeHtml(item.channel || "unknown channel")} - ${escapeHtml(item.count)} hits</span>
      <span>${escapeHtml(formatDateTime(item.last_seen))}</span>
    `;
    list.appendChild(card);
  });
}

function renderSites() {
  const list = document.querySelector("#site-list");
  list.innerHTML = "";
  adminState.config.allowed_sites.forEach((site, index) => {
    const card = document.createElement("article");
    card.className = "item-card";
    card.innerHTML = `
      <strong>${escapeHtml(site.label)}</strong>
      <button type="button" data-remove-site="${index}">Remove</button>
      <span>${escapeHtml(site.domain)} - ${escapeHtml(site.url)}</span>
    `;
    list.appendChild(card);
  });
}

function renderConfigList(field, selector) {
  const list = document.querySelector(selector);
  list.innerHTML = "";
  const values = adminState.config.filtering[field];
  const count = document.querySelector(`[data-rule-count="${field}"]`);
  if (count) count.textContent = String(values.length);
  const filter = document.querySelector(`[data-rule-filter="${field}"]`)?.value.trim().toLowerCase() || "";
  const visibleValues = values
    .map((value, index) => ({ value, index }))
    .filter((item) => !filter || item.value.toLowerCase().includes(filter));
  if (!visibleValues.length) {
    list.innerHTML = '<p class="empty">Empty.</p>';
    return;
  }
  visibleValues.forEach(({ value, index }) => {
    const card = document.createElement("article");
    card.className = "item-card rule-chip";
    card.innerHTML = `
      <strong>${escapeHtml(value)}</strong>
      <button type="button" aria-label="Remove ${escapeHtml(value)}" data-remove-field="${field}" data-remove-index="${index}">x</button>
    `;
    list.appendChild(card);
  });
}

function splitRuleInput(value) {
  return value
    .split(/[\n,]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function addUniqueConfigValues(field, value) {
  const list = adminState.config.filtering[field];
  splitRuleInput(value).forEach((normalized) => {
    if (!list.some((item) => item.toLowerCase() === normalized.toLowerCase())) list.push(normalized);
  });
}

function clampInteger(selector, min, max, fallback) {
  const value = Number.parseInt(document.querySelector(selector).value, 10);
  if (!Number.isFinite(value)) return fallback;
  return Math.min(Math.max(value, min), max);
}

function syncSettings() {
  adminState.config.limits.daily_minutes = clampInteger("#daily-minutes", 1, 1440, 90);
  adminState.config.parent.default_unrestricted_minutes = clampInteger("#unrestricted-minutes-input", 1, 240, 30);
  adminState.config.filtering.max_duration_seconds = clampInteger("#max-duration-seconds", 1, 86400, 3600);
  adminState.config.filtering.short_video_max_seconds = clampInteger("#short-video-max-seconds", 1, 600, 60);
  adminState.config.filtering.short_video_decision = document.querySelector("#short-video-decision").value;
  adminState.config.youtube.max_results = clampInteger("#youtube-max-results", 1, 25, 20);
  adminState.config.youtube.safe_search = document.querySelector("#youtube-safe-search").value;
  adminState.config.youtube.region_code = document.querySelector("#youtube-region-code").value.trim().toUpperCase() || "US";
  adminState.config.filtering.default_decision = document.querySelector("#default-decision").value;
  if (!adminState.config.display) adminState.config.display = {};
  adminState.config.display.mode = document.querySelector("#display-mode").value;
}

function formatDateTime(value) {
  if (!value) return "unknown time";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function formatBytes(bytes) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = Number(bytes) || 0;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  const digits = value >= 10 || unitIndex === 0 ? 0 : 1;
  return `${value.toFixed(digits)} ${units[unitIndex]}`;
}

async function saveConfig() {
  saveStatus.textContent = "Saving...";
  syncSettings();
  const parentPin = document.querySelector("#parent-pin").value.trim();
  const viewPin = document.querySelector("#view-pin").value.trim();
  const remotePin = document.querySelector("#remote-pin").value.trim();
  if (parentPin && !/^\d{4,12}$/.test(parentPin)) {
    saveStatus.textContent = "Parent PIN must be 4-12 digits.";
    return;
  }
  if (viewPin && !/^\d{4,12}$/.test(viewPin)) {
    saveStatus.textContent = "Viewing PIN must be 4-12 digits.";
    return;
  }
  if (remotePin && !/^\d{4,12}$/.test(remotePin)) {
    saveStatus.textContent = "Remote PIN must be 4-12 digits.";
    return;
  }
  if (parentPin && viewPin && parentPin === viewPin) {
    saveStatus.textContent = "Parent PIN and viewing PIN must be different.";
    return;
  }
  if (parentPin && remotePin && parentPin === remotePin) {
    saveStatus.textContent = "Parent PIN and remote PIN must be different.";
    return;
  }
  if (viewPin && remotePin && viewPin === remotePin) {
    saveStatus.textContent = "Viewing PIN and remote PIN must be different.";
    return;
  }
  const response = await fetch("/api/parent/config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      pin: adminState.pin,
      config: adminState.config,
      parent_pin: parentPin || null,
      view_pin: viewPin || null,
      remote_pin: remotePin || null,
    }),
  });
  saveStatus.textContent = response.ok ? "Saved." : "Save failed.";
  if (response.ok) {
    if (parentPin) {
      adminState.pin = parentPin;
      sessionStorage.setItem("kidPortalAdminPin", parentPin);
    }
    document.querySelector("#parent-pin").value = "";
    document.querySelector("#view-pin").value = "";
    document.querySelector("#remote-pin").value = "";
    await loadAdminState();
  }
}

async function startTerminalMode() {
  saveStatus.textContent = "Starting terminal mode...";
  try {
    await postJson("/api/parent/terminal/start", { pin: adminState.pin });
    saveStatus.textContent = "Terminal mode starting on Raspberry Pi display.";
  } catch (error) {
    saveStatus.textContent = "Terminal mode failed.";
  }
}

async function returnToKiosk() {
  saveStatus.textContent = "Returning to kiosk...";
  try {
    await postJson("/api/parent/kiosk/start", { pin: adminState.pin });
    saveStatus.textContent = "Kiosk starting.";
  } catch (error) {
    saveStatus.textContent = "Kiosk start failed.";
  }
}

async function restartKiosk() {
  const confirmed = window.confirm("Restart the kiosk browser on the Raspberry Pi display?");
  if (!confirmed) return;
  saveStatus.textContent = "Restarting kiosk...";
  try {
    await postJson("/api/parent/kiosk/restart", { pin: adminState.pin });
    saveStatus.textContent = "Kiosk restart requested.";
  } catch (error) {
    saveStatus.textContent = error.message || "Kiosk restart failed.";
  }
}

async function rebootSystem() {
  const confirmed = window.confirm("Restart the whole Raspberry Pi now?");
  if (!confirmed) return;
  saveStatus.textContent = "Restarting Raspberry Pi...";
  try {
    await postJson("/api/parent/system/reboot", { pin: adminState.pin });
    saveStatus.textContent = "Raspberry Pi reboot requested. It will be offline briefly.";
  } catch (error) {
    saveStatus.textContent = error.message || "Raspberry Pi reboot failed.";
  }
}

function renderSoftwareUpdateStatus(status) {
  const state = document.querySelector("#software-update-state");
  const path = document.querySelector("#software-update-path");
  const log = document.querySelector("#software-update-log");
  const button = document.querySelector("#update-system-software");
  if (!state || !path || !log || !button) return;

  button.disabled = Boolean(status.running);
  path.textContent = status.log_path || "";
  if (status.running) {
    state.textContent = "Software update running...";
  } else if (status.exists) {
    state.textContent = "Software update idle. Last output below.";
  } else {
    state.textContent = "No update output yet.";
  }

  log.hidden = !status.log;
  log.textContent = status.log || "";
  if (status.log) {
    log.scrollTop = log.scrollHeight;
  }
}

function stopSoftwareUpdatePolling() {
  if (!softwareUpdatePollTimer) return;
  clearInterval(softwareUpdatePollTimer);
  softwareUpdatePollTimer = null;
}

async function loadSoftwareUpdateStatus({ silent = false } = {}) {
  if (!adminState.pin) return null;
  try {
    const status = await postJson("/api/parent/software/update/status", { pin: adminState.pin });
    renderSoftwareUpdateStatus(status);
    if (!status.running) {
      stopSoftwareUpdatePolling();
    }
    return status;
  } catch (error) {
    if (!silent) {
      saveStatus.textContent = error.message || "Software update status unavailable.";
    }
    return null;
  }
}

function startSoftwareUpdatePolling() {
  stopSoftwareUpdatePolling();
  loadSoftwareUpdateStatus();
  softwareUpdatePollTimer = setInterval(() => loadSoftwareUpdateStatus({ silent: true }), 4000);
}

async function updateSystemSoftware() {
  const button = document.querySelector("#update-system-software");
  const confirmed = window.confirm("Run Raspberry Pi software update now? This can take several minutes.");
  if (!confirmed) return;
  button.disabled = true;
  saveStatus.textContent = "Starting Raspberry Pi software update...";
  try {
    await postJson("/api/parent/software/update", { pin: adminState.pin });
    saveStatus.textContent = "Software update started. Keep the Pi powered on.";
    startSoftwareUpdatePolling();
  } catch (error) {
    saveStatus.textContent = error.message || "Software update failed to start.";
    button.disabled = false;
  }
}

async function applyDisplayMode() {
  const mode = document.querySelector("#display-mode").value;
  saveStatus.textContent = `Switching display to ${mode}...`;
  try {
    const state = await postJson("/api/parent/display", { pin: adminState.pin, mode });
    if (!adminState.config.display) adminState.config.display = {};
    adminState.config.display.mode = mode;
    saveStatus.textContent = state.current_resolution
      ? `Display switched to ${state.current_resolution}.`
      : `Display mode saved: ${state.configured_mode}.`;
  } catch (error) {
    saveStatus.textContent = error.message || "Display mode update failed.";
  }
}

async function saveYouTubeKey(event) {
  event.preventDefault();
  const input = document.querySelector("#youtube-api-key");
  const apiKey = input.value.trim();
  if (!apiKey) {
    saveStatus.textContent = "Paste an API key first.";
    return;
  }
  saveStatus.textContent = "Saving YouTube API key...";
  try {
    const result = await fetch("/api/parent/youtube/key", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pin: adminState.pin, api_key: apiKey }),
    });
    if (!result.ok) {
      let detail = "YouTube API key save failed.";
      try {
        detail = (await result.json()).detail || detail;
      } catch (error) {
        detail = "YouTube API key save failed.";
      }
      throw new Error(detail);
    }
    const data = await result.json();
    input.value = "";
    renderYouTubeKeyStatus(data.youtube);
    saveStatus.textContent = "YouTube API key saved. Search cache cleared.";
  } catch (error) {
    saveStatus.textContent = error.message || "YouTube API key save failed.";
  }
}

async function clearYouTubeKey() {
  saveStatus.textContent = "Clearing YouTube API key...";
  try {
    const data = await postJson("/api/parent/youtube/key", { pin: adminState.pin }, "DELETE");
    renderYouTubeKeyStatus(data.youtube);
    document.querySelector("#youtube-api-key").value = "";
    saveStatus.textContent = "YouTube API key cleared. Search cache cleared.";
  } catch (error) {
    saveStatus.textContent = error.message || "YouTube API key clear failed.";
  }
}

async function updateContentLanAccess(event) {
  const toggle = event.target;
  const enabled = toggle.checked;
  toggle.disabled = true;
  saveStatus.textContent = enabled ? "Opening content port 8080..." : "Closing content port 8080...";
  try {
    const state = await postJson("/api/parent/network-access", { pin: adminState.pin, enabled });
    renderNetworkAccess(state, null);
    saveStatus.textContent = state.content_lan_enabled ? "Content port 8080 is open on LAN." : "Content port 8080 is closed on LAN.";
  } catch (error) {
    toggle.checked = !enabled;
    saveStatus.textContent = "Network access update failed.";
  } finally {
    toggle.disabled = false;
  }
}

function lockAdmin() {
  adminState.pin = "";
  adminState.config = null;
  sessionStorage.removeItem("kidPortalAdminPin");
  adminPanel.hidden = true;
  signOutButton.hidden = true;
  loginCard.hidden = false;
  document.querySelector("#pin").value = "";
  loginStatus.textContent = "Signed out.";
}

function shouldUseAdminKeyboard(element) {
  if (!(element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement)) return false;
  if (element.disabled || element.readOnly || element.dataset.keyboard === "off") return false;
  return !["button", "checkbox", "file", "hidden", "radio", "range", "reset", "submit"].includes(element.type);
}

function adminKeyboardMode(element) {
  return element.inputMode === "numeric" || element.type === "number" || element.type === "tel" ? "numeric" : "text";
}

function adminKeyboardPreview(element) {
  if (!element) return "";
  if (element.type === "password" && element.value) return "•".repeat(element.value.length);
  return element.value || element.placeholder || "";
}

function renderAdminKeyboard() {
  const keyboard = document.querySelector("#admin-keyboard");
  const keys = document.querySelector("#admin-keyboard-keys");
  document.querySelector("#admin-keyboard-preview").textContent = adminKeyboardPreview(adminState.keyboardInput);
  keys.innerHTML = "";
  const layout = adminState.keyboardMode === "numeric"
    ? adminKeyboardLayouts.numeric
    : adminKeyboardLayouts.text[adminState.keyboardLanguage];
  layout.forEach((row) => {
    const rowNode = document.createElement("div");
    rowNode.className = "admin-keyboard-row";
    row.forEach((key) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "admin-keyboard-key";
      button.textContent = key;
      if (["RU", "EN", "Back", "Space", "Clear", "Hide", "Enter"].includes(key)) button.classList.add("is-action");
      if (key === "Space") button.classList.add("is-space");
      if (key === "Enter") button.classList.add("is-enter");
      button.addEventListener("click", () => pressAdminKeyboardKey(key));
      rowNode.appendChild(button);
    });
    keys.appendChild(rowNode);
  });
  keyboard.hidden = false;
}

function showAdminKeyboard(element) {
  if (!isKioskAdmin || !shouldUseAdminKeyboard(element)) return;
  adminState.keyboardInput = element;
  adminState.keyboardMode = adminKeyboardMode(element);
  document.body.classList.add("admin-keyboard-open");
  renderAdminKeyboard();
}

function hideAdminKeyboard({ restoreFocus = false } = {}) {
  const input = adminState.keyboardInput;
  document.querySelector("#admin-keyboard").hidden = true;
  document.body.classList.remove("admin-keyboard-open");
  adminState.keyboardInput = null;
  if (restoreFocus && input) input.focus({ preventScroll: true });
}

function pressAdminKeyboardKey(key) {
  const input = adminState.keyboardInput;
  if (!input) return;
  if (key === "Hide") {
    hideAdminKeyboard({ restoreFocus: true });
    return;
  }
  if (key === "RU" || key === "EN") {
    adminState.keyboardLanguage = key === "RU" ? "ru" : "en";
    renderAdminKeyboard();
    return;
  }
  if (key === "Enter") {
    const form = input.form;
    hideAdminKeyboard();
    if (form) form.requestSubmit();
    return;
  }
  if (key === "Back") input.value = input.value.slice(0, -1);
  else if (key === "Clear") input.value = "";
  else if (key === "Space") input.value += " ";
  else input.value += key;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  renderAdminKeyboard();
}

function visibleAdminControls() {
  return [...document.querySelectorAll("a[href], button, input, select, textarea")]
    .filter((element) => !element.disabled && !element.hidden && element.offsetParent !== null);
}

function moveAdminFocus(direction) {
  const controls = visibleAdminControls();
  if (!controls.length) return;
  const current = controls.includes(document.activeElement) ? document.activeElement : controls[0];
  const currentRect = current.getBoundingClientRect();
  const currentX = currentRect.left + currentRect.width / 2;
  const currentY = currentRect.top + currentRect.height / 2;
  let best = null;
  let bestScore = Number.POSITIVE_INFINITY;
  controls.forEach((candidate) => {
    if (candidate === current) return;
    const rect = candidate.getBoundingClientRect();
    const dx = rect.left + rect.width / 2 - currentX;
    const dy = rect.top + rect.height / 2 - currentY;
    const primary = direction === "left" ? -dx : direction === "right" ? dx : direction === "up" ? -dy : dy;
    if (primary <= 0) return;
    const secondary = direction === "left" || direction === "right" ? Math.abs(dy) : Math.abs(dx);
    const score = primary + secondary * 2.5;
    if (score < bestScore) {
      best = candidate;
      bestScore = score;
    }
  });
  const target = best || current;
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: "nearest", inline: "nearest" });
}

if (isKioskAdmin) {
  document.querySelectorAll("input, textarea").forEach((element) => {
    element.addEventListener("focus", () => showAdminKeyboard(element));
    element.addEventListener("click", () => showAdminKeyboard(element));
    element.addEventListener("input", () => {
      if (adminState.keyboardInput === element) renderAdminKeyboard();
    });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key.startsWith("Arrow")) {
      event.preventDefault();
      moveAdminFocus(event.key.replace("Arrow", "").toLowerCase());
    } else if (event.key === "Escape") {
      event.preventDefault();
      if (!document.querySelector("#admin-keyboard").hidden) hideAdminKeyboard({ restoreFocus: true });
      else window.location.assign("/");
    }
  });
}

document.querySelector("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  adminState.pin = document.querySelector("#pin").value;
  loginStatus.textContent = "Unlocking...";
  try {
    await loadAdminState();
    loginStatus.textContent = "";
  } catch (error) {
    sessionStorage.removeItem("kidPortalAdminPin");
    loginStatus.textContent = error.status === 429 ? error.message : "Invalid PIN or portal unavailable.";
  }
});

document.querySelector("#refresh-state").addEventListener("click", () => loadAdminState());
signOutButton.addEventListener("click", lockAdmin);
document.querySelector("#save-config").addEventListener("click", saveConfig);
document.querySelector("#exit-to-terminal").addEventListener("click", startTerminalMode);
document.querySelector("#return-to-kiosk").addEventListener("click", returnToKiosk);
document.querySelector("#restart-kiosk").addEventListener("click", restartKiosk);
document.querySelector("#reboot-system").addEventListener("click", rebootSystem);
document.querySelector("#update-system-software").addEventListener("click", updateSystemSoftware);
document.querySelector("#apply-display-mode").addEventListener("click", applyDisplayMode);
document.querySelector("#youtube-key-form").addEventListener("submit", saveYouTubeKey);
document.querySelector("#clear-youtube-key").addEventListener("click", clearYouTubeKey);
document.querySelector("#content-lan-toggle").addEventListener("change", updateContentLanAccess);
document.querySelector("#scan-wifi").addEventListener("click", scanWifi);
document.querySelector("#wifi-form").addEventListener("submit", connectWifi);
document.querySelector("#wifi-list").addEventListener("click", (event) => {
  const button = event.target.closest("[data-wifi-ssid]");
  if (button) selectWifiNetwork(button);
});
document.querySelector("#clear-history").addEventListener("click", async () => {
  await postJson("/api/admin/youtube/history/clear", { pin: adminState.pin });
  await loadAdminState();
});

document.querySelector(".tab-nav").addEventListener("click", (event) => {
  const button = event.target.closest("[data-tab-target]");
  if (!button) return;
  activateTab(button.dataset.tabTarget);
});

document.querySelector("#site-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!adminState.config) return;
  const label = document.querySelector("#site-label").value.trim();
  const domain = document.querySelector("#site-domain").value.trim();
  const url = document.querySelector("#site-url").value.trim();
  if (!label || !domain || !url) return;
  adminState.config.allowed_sites.push({ label, domain, url });
  event.target.reset();
  renderSites();
});

document.querySelector("#site-list").addEventListener("click", (event) => {
  const button = event.target.closest("[data-remove-site]");
  if (!button || !adminState.config) return;
  adminState.config.allowed_sites.splice(Number(button.dataset.removeSite), 1);
  renderSites();
});

document.querySelectorAll("[data-list-form]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!adminState.config) return;
    const input = form.querySelector("input");
    addUniqueConfigValues(form.dataset.listForm, input.value);
    input.value = "";
    renderConfigList(form.dataset.listForm, `#${form.closest(".rule-panel").querySelector(".item-list").id}`);
  });
});

document.querySelectorAll("[data-rule-filter]").forEach((input) => {
  input.addEventListener("input", () => {
    renderConfigList(input.dataset.ruleFilter, `#${input.closest(".rule-panel").querySelector(".item-list").id}`);
  });
});

document.querySelector(".rules-grid").addEventListener("click", (event) => {
  const button = event.target.closest("[data-remove-field]");
  if (!button || !adminState.config) return;
  const field = button.dataset.removeField;
  adminState.config.filtering[field].splice(Number(button.dataset.removeIndex), 1);
  renderConfigList(field, `#${button.closest(".item-list").id}`);
});

if (adminState.pin) {
  loadAdminState().catch(() => sessionStorage.removeItem("kidPortalAdminPin"));
}
