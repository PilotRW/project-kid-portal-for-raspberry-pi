const state = {
  focusables: [],
  focusedIndex: 0,
  activeInput: null,
  keyboardMode: "text",
  keyboardLanguage: "en",
  pendingApprovalVideo: null,
  pendingApprovalStart: 0,
};

const views = {
  home: document.querySelector("#home"),
  youtube: document.querySelector("#youtube"),
};

const builtinTiles = [
  {
    label: "YouTube",
    action: "youtube",
    theme: "youtube",
  },
];

const siteTileThemes = [
  { match: /disney/i, theme: "disney" },
  { match: /netflix/i, theme: "netflix" },
  { match: /rezka/i, theme: "rezka" },
  { match: /orf kids|kids\.orf/i, theme: "orf-kids" },
  { match: /orf live|on\.orf/i, theme: "orf-live" },
];

const sourceOrder = ["youtube", "rezka-hd", "netflix", "disney", "orf-kids"];

const keyboardLayouts = {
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
    ["Enter", "Hide"],
  ],
};

function showView(name) {
  Object.entries(views).forEach(([key, node]) => node.classList.toggle("active", key === name));
  document.querySelector(".shell").scrollTop = 0;
  state.focusedIndex = 0;
  hideKeyboard();
  refreshFocus();
  if (name === "home") focusElement(document.querySelector("#tiles button"));
}

function refreshFocus() {
  const previous = state.focusables[state.focusedIndex];
  const pageFocusables = [...document.querySelectorAll(".view.active button, .view.active input, .view.active select, .view.active textarea, .view.active a[href]")]
    .filter((item) => !item.disabled && item.offsetParent !== null);
  const keyboardFocusables = document.querySelector("#keyboard").hidden
    ? []
    : [...document.querySelectorAll("#keyboard button")].filter((item) => !item.disabled && item.offsetParent !== null);
  state.focusables = [...pageFocusables, ...keyboardFocusables];
  const preservedIndex = state.focusables.indexOf(previous);
  state.focusedIndex = preservedIndex < 0
    ? Math.min(state.focusedIndex, Math.max(state.focusables.length - 1, 0))
    : preservedIndex;
  setFocus(state.focusedIndex);
}

function focusElement(element) {
  const index = state.focusables.indexOf(element);
  if (index >= 0) setFocus(index);
}

function setFocus(index) {
  state.focusables.forEach((item) => item.classList.remove("focus"));
  const target = state.focusables[index];
  if (!target) return;
  state.focusedIndex = index;
  target.classList.add("focus");
  target.focus({ preventScroll: true });
  ensureFocusVisible(target);
}

function ensureFocusVisible(target) {
  const shell = document.querySelector(".shell");
  if (!shell) return;
  const margin = 18;
  const targetRect = target.getBoundingClientRect();
  const shellRect = shell.getBoundingClientRect();
  const keyboard = document.querySelector("#keyboard");
  const keyboardRect = keyboard && !keyboard.hidden ? keyboard.getBoundingClientRect() : null;
  const visibleTop = shellRect.top + margin;
  const visibleBottom = Math.min(shellRect.bottom, keyboardRect ? keyboardRect.top : shellRect.bottom) - margin;

  if (targetRect.top < visibleTop) {
    shell.scrollBy({ top: targetRect.top - visibleTop, behavior: "auto" });
  } else if (targetRect.bottom > visibleBottom) {
    shell.scrollBy({ top: targetRect.bottom - visibleBottom, behavior: "auto" });
  }
}

function moveFocus(delta) {
  if (!state.focusables.length) return;
  const next = (state.focusedIndex + delta + state.focusables.length) % state.focusables.length;
  setFocus(next);
}

function focusCenter(element) {
  const rect = element.getBoundingClientRect();
  return {
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
    rect,
  };
}

function directionalScore(direction, current, candidate) {
  const dx = candidate.x - current.x;
  const dy = candidate.y - current.y;
  const axisDistance = direction === "left" || direction === "right" ? Math.abs(dx) : Math.abs(dy);
  const crossDistance = direction === "left" || direction === "right" ? Math.abs(dy) : Math.abs(dx);
  return axisDistance * 2 + crossDistance * 3;
}

function isCandidateInDirection(direction, current, candidate) {
  const horizontalOverlap = candidate.rect.left < current.rect.right && candidate.rect.right > current.rect.left;
  const verticalOverlap = candidate.rect.top < current.rect.bottom && candidate.rect.bottom > current.rect.top;
  const dx = candidate.x - current.x;
  const dy = candidate.y - current.y;
  const tolerance = 8;

  if (direction === "right") return dx > tolerance || (verticalOverlap && candidate.rect.left >= current.rect.right - tolerance);
  if (direction === "left") return dx < -tolerance || (verticalOverlap && candidate.rect.right <= current.rect.left + tolerance);
  if (direction === "down") return dy > tolerance || (horizontalOverlap && candidate.rect.top >= current.rect.bottom - tolerance);
  if (direction === "up") return dy < -tolerance || (horizontalOverlap && candidate.rect.bottom <= current.rect.top + tolerance);
  return false;
}

function moveFocusDirection(direction) {
  if (!state.focusables.length) return;
  const currentElement = state.focusables[state.focusedIndex];
  if (!currentElement) {
    setFocus(0);
    return;
  }
  const current = focusCenter(currentElement);
  const isHome = views.home.classList.contains("active");
  const horizontal = direction === "left" || direction === "right";
  const candidates = state.focusables
    .map((element, index) => ({ element, index, ...focusCenter(element) }))
    .filter((candidate) => candidate.index !== state.focusedIndex && isCandidateInDirection(direction, current, candidate))
    .filter((candidate) => !isHome || !horizontal ||
      (candidate.rect.top < current.rect.bottom && candidate.rect.bottom > current.rect.top))
    .sort((a, b) => directionalScore(direction, current, a) - directionalScore(direction, current, b));

  if (candidates[0]) {
    setFocus(candidates[0].index);
    return;
  }

  if (isHome) return;
  if (direction === "right" || direction === "down") {
    moveFocus(1);
  } else {
    moveFocus(-1);
  }
}

async function loadTiles() {
  let sites = [];
  try {
    const response = await fetch("/api/sites");
    if (!response.ok) throw new Error("Sources unavailable");
    sites = await response.json();
  } catch {
    const status = document.querySelector("#sources-status");
    status.hidden = false;
    status.textContent = "Не вдалося завантажити джерела.";
  }
  const tiles = [
    ...builtinTiles,
    ...sites.map((site) => ({
      label: site.domain === "nd.hdrezka.pl" && site.label === "HD Rezka" ? "ХД Резка" : site.label,
      action: "site",
      url: site.url,
      theme: site.domain === "nd.hdrezka.pl" ? "rezka-hd" : siteTileTheme(site),
    })),
  ];
  const rank = (tile) => {
    const index = sourceOrder.indexOf(tile.theme);
    return index < 0 ? sourceOrder.length : index;
  };
  tiles.sort((a, b) => rank(a) - rank(b));
  const container = document.querySelector("#tiles");
  container.innerHTML = "";
  tiles.forEach((tile) => {
    const button = document.createElement("button");
    button.className = `source-tile source-${tile.theme}`;
    button.type = "button";
    const mark = tile.theme === "youtube" ? '<span class="source-play" aria-hidden="true"></span>' : "";
    button.innerHTML = `
      <span class="source-art" aria-hidden="true"></span>
      <span class="source-caption">${mark}<span class="source-name">${escapeHtml(tile.label)}</span></span>`;
    button.addEventListener("click", () => handleTile(tile));
    container.appendChild(button);
  });
  refreshFocus();
  if (views.home.classList.contains("active")) focusElement(container.firstElementChild);
}

function siteTileTheme(site) {
  const source = `${site.label} ${site.domain} ${site.url}`;
  return siteTileThemes.find((item) => item.match.test(source))?.theme || "default";
}

function handleTile(tile) {
  if (tile.action === "youtube") {
    showView("youtube");
    loadYouTubeStatus();
    loadSearchHistory();
  }
  if (tile.action === "site") window.location.href = tile.url;
}

function formatDuration(seconds) {
  const minutes = Math.floor(seconds / 60);
  const remainder = String(seconds % 60).padStart(2, "0");
  return minutes < 60
    ? `${minutes}:${remainder}`
    : `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}:${remainder}`;
}

function renderMediaShelf(id, entries, resume) {
  const section = document.querySelector(`#${id}`);
  const grid = section.querySelector(".media-grid");
  section.hidden = entries.length === 0;
  grid.replaceChildren();
  entries.forEach((video) => {
    const button = document.createElement("button");
    button.className = "media-card";
    button.type = "button";
    const duration = Number(video.duration_seconds);
    const ratio = duration > 0 ? Math.min(Math.max((Number(video.position) || 0) / duration, 0), 1) : 0;
    const thumbnail = video.thumbnail_url
      ? `<img src="${escapeHtml(proxiedThumbnailUrl(video.thumbnail_url))}" alt="" loading="lazy">`
      : "";
    button.innerHTML = `
      <span class="media-art">
        <span aria-hidden="true">YouTube</span>
        ${thumbnail}
        ${duration > 0 ? `<span class="media-duration">${formatDuration(duration)}</span>` : ""}
        ${resume && ratio > 0 ? `<span class="media-progress" aria-hidden="true"><span style="width:${ratio * 100}%"></span></span>` : ""}
      </span>
      <strong>${escapeHtml(video.title)}</strong>
      <small>${escapeHtml(video.channel_title || "YouTube")}</small>`;
    button.querySelector("img")?.addEventListener("error", (event) => event.target.remove(), { once: true });
    button.addEventListener("click", () => {
      const start = resume && Number.isSafeInteger(video.position) ? video.position : 0;
      if (video.requires_approval) {
        handleTile(builtinTiles[0]);
        requestViewApproval(video, start);
      } else {
        openVideo(video.video_id, start);
      }
    });
    grid.appendChild(button);
  });
}

function renderHomeMedia() {
  renderMediaShelf("recently-watched", viewedVideos.recent(), true);
  renderMediaShelf("favorite-videos", viewedVideos.favorites(), false);
}

const clockFormat = new Intl.DateTimeFormat("uk-UA", { hour: "2-digit", minute: "2-digit" });
function updateClock() {
  const now = new Date();
  const clock = document.querySelector("#portal-clock");
  clock.dateTime = now.toISOString();
  clock.textContent = clockFormat.format(now);
}

async function searchYouTube(event) {
  event.preventDefault();
  const query = document.querySelector("#youtube-query").value.trim();
  if (!query) return;
  hideKeyboard();
  refreshFocus();
  const results = document.querySelector("#youtube-results");
  const status = document.querySelector("#youtube-status");
  document.querySelector("#view-approval-panel").hidden = true;
  state.pendingApprovalVideo = null;
  results.innerHTML = "";
  status.textContent = "Searching...";
  try {
    const response = await fetch(`/api/youtube/search?q=${encodeURIComponent(query)}`);
    if (!response.ok) {
      let detail = `Search failed: ${response.status}`;
      try {
        const payload = await response.json();
        detail = payload.detail || detail;
      } catch (error) {
        detail = `Search failed: ${response.status}`;
      }
      throw new Error(detail);
    }
    const data = await response.json();
    loadSearchHistory();
    status.textContent = data.notice || `${data.results.length} filtered results`;
    if (!data.results.length) {
      results.innerHTML = '<p class="empty-state">No allowed results found.</p>';
    }
    data.results.forEach((item) => {
      const isAllowed = item.decision === "ALLOW";
      const needsApproval = item.decision === "REQUIRE_PARENT_APPROVAL";
      const card = document.createElement(isAllowed || needsApproval ? "button" : "article");
      const decisionClass = item.decision === "BLOCK" ? "block" : item.decision === "REQUIRE_PARENT_APPROVAL" ? "approval" : "";
      const thumbnail = item.video.thumbnail_url
        ? `<img src="${escapeHtml(proxiedThumbnailUrl(item.video.thumbnail_url))}" alt="" loading="lazy">`
        : '<span class="thumbnail-placeholder">No preview</span>';
      card.className = `result-card ${isAllowed ? "playable" : ""} ${needsApproval ? "approval-needed" : ""}`;
      if (isAllowed || needsApproval) {
        card.type = "button";
      }
      if (isAllowed) {
        card.addEventListener("click", () => openVideo(item.video.video_id));
      }
      if (needsApproval) {
        card.addEventListener("click", () => requestViewApproval(item.video));
      }
      const reasonText = item.decision === "BLOCK"
        ? "Blocked by filters"
        : item.reasons.join(", ");
      card.innerHTML = `
        <span class="video-thumbnail">
          ${thumbnail}
          <span class="decision ${decisionClass}">${item.decision}</span>
        </span>
        <span class="result-copy">
          <h3>${escapeHtml(item.video.title)}</h3>
          <p>${escapeHtml(item.video.channel_title)}</p>
          <small>${escapeHtml(reasonText)}</small>
        </span>
      `;
      results.appendChild(card);
    });
  } catch (error) {
    status.textContent = error.message || "Search failed. Check YouTube API configuration.";
  }
  refreshFocus();
}

async function loadYouTubeStatus() {
  const badge = document.querySelector("#youtube-mode");
  try {
    const response = await fetch("/api/youtube/status");
    if (!response.ok) throw new Error(`Status failed: ${response.status}`);
    const data = await response.json();
    badge.textContent = data.mode;
    badge.classList.toggle("live", data.mode === "live");
  } catch (error) {
    badge.textContent = "unknown";
    badge.classList.remove("live");
  }
}

async function loadSearchHistory() {
  const container = document.querySelector("#search-history");
  const clearButton = document.querySelector("#clear-history");
  try {
    const response = await fetch("/api/youtube/history");
    if (!response.ok) throw new Error(`History failed: ${response.status}`);
    const data = await response.json();
    container.innerHTML = "";
    clearButton.hidden = true;
    if (!data.items.length) {
      container.innerHTML = '<p class="history-empty">No searches yet</p>';
      refreshFocus();
      return;
    }
    data.items.forEach((item) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "history-chip";
      button.setAttribute("aria-label", `${item.query}, ${item.mode}, ${item.result_count} results`);
      button.innerHTML = `<span>${escapeHtml(item.query)}</span><small>${escapeHtml(item.mode)} - ${item.result_count} results</small>`;
      button.addEventListener("click", () => runHistorySearch(item.query));
      container.appendChild(button);
    });
  } catch (error) {
    container.innerHTML = '<p class="history-empty">History unavailable</p>';
  }
  refreshFocus();
}

function runHistorySearch(query) {
  const input = document.querySelector("#youtube-query");
  input.value = query;
  input.form.requestSubmit();
}

async function clearSearchHistory() {
  await fetch("/api/youtube/history", { method: "DELETE" });
  loadSearchHistory();
}

function requestViewApproval(video, start = 0) {
  if (video.video_id.startsWith("demo-")) {
    document.querySelector("#youtube-status").textContent = "Demo result cannot be played. Configure YOUTUBE_API_KEY for live videos.";
    return;
  }
  state.pendingApprovalVideo = video;
  state.pendingApprovalStart = start;
  document.querySelector("#view-approval-title").textContent = video.title;
  document.querySelector("#view-approval-pin").value = "";
  document.querySelector("#view-approval-panel").hidden = false;
  document.querySelector("#youtube-status").textContent = "Enter the separate viewing PIN.";
  refreshFocus();
}

function cancelViewApproval() {
  state.pendingApprovalVideo = null;
  document.querySelector("#view-approval-pin").value = "";
  document.querySelector("#view-approval-panel").hidden = true;
  document.querySelector("#youtube-status").textContent = "";
  hideKeyboard();
  refreshFocus();
}

async function unlockViewApproval(event) {
  event.preventDefault();
  hideKeyboard();
  refreshFocus();
  if (!state.pendingApprovalVideo) return;
  const pin = document.querySelector("#view-approval-pin").value.trim();
  const response = await fetch("/api/youtube/approval/unlock", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin, video_id: state.pendingApprovalVideo.video_id }),
  });
  if (!response.ok) {
    document.querySelector("#youtube-status").textContent = "Invalid viewing PIN.";
    return;
  }
  const data = await response.json();
  window.location.href = data.watch_url + watchStartQuery(state.pendingApprovalStart);
}

function watchStartQuery(start) {
  return start >= 5 ? `?start=${start}` : "";
}

function openVideo(videoId, start = 0) {
  if (videoId.startsWith("demo-")) {
    document.querySelector("#youtube-status").textContent = "Demo result cannot be played. Configure YOUTUBE_API_KEY for live videos.";
    return;
  }
  window.location.href = `/youtube/watch/${encodeURIComponent(videoId)}${watchStartQuery(start)}`;
}

function proxiedThumbnailUrl(url) {
  return `/api/youtube/thumbnail?url=${encodeURIComponent(url)}`;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "\"": "&quot;",
    "'": "&#039;",
  }[char]));
}

function showKeyboard(input) {
  const keyboard = document.querySelector("#keyboard");
  const alreadyOpenForInput = !keyboard.hidden && state.activeInput === input;
  if (alreadyOpenForInput) return;
  state.activeInput = input;
  state.keyboardMode = keyboardModeForInput(input);
  document.body.classList.add("keyboard-open");
  keyboard.hidden = false;
  renderKeyboard();
  refreshFocus();
}

function hideKeyboard() {
  document.body.classList.remove("keyboard-open");
  document.querySelector("#keyboard").hidden = true;
  state.activeInput = null;
}

function renderKeyboard() {
  const keys = document.querySelector("#keyboard-keys");
  const preview = document.querySelector("#keyboard-preview");
  const input = state.activeInput;
  preview.textContent = keyboardPreviewText(input);
  keys.innerHTML = "";
  const layout = state.keyboardMode === "text"
    ? keyboardLayouts.text[state.keyboardLanguage]
    : keyboardLayouts.numeric;
  layout.forEach((row) => {
    const rowNode = document.createElement("div");
    rowNode.className = "keyboard-row";
    if (row.some((key) => ["Space", "Enter", "Hide", "Clear", "Back", "RU", "EN"].includes(key))) {
      rowNode.classList.add("keyboard-row-actions");
    }
    row.forEach((key) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "keyboard-key";
      button.dataset.key = key;
      button.textContent = key;
      if (["Space", "Clear", "Enter", "Hide", "RU", "EN"].includes(key)) {
        button.classList.add("wide");
      }
      if (["RU", "EN"].includes(key)) {
        button.classList.add("language-key");
      }
      if (key === "Space") {
        button.classList.add("space-key");
      }
      if (key === "Enter") {
        button.classList.add("enter-key");
      }
      button.addEventListener("click", () => pressKeyboardKey(key));
      rowNode.appendChild(button);
    });
    keys.appendChild(rowNode);
  });
}

function keyboardPreviewText(input) {
  if (!input) return "";
  if (input.type === "password" && input.value) {
    return "•".repeat(input.value.length);
  }
  return input.value || input.placeholder || "";
}

function pressKeyboardKey(key) {
  const input = state.activeInput;
  if (!input) return;
  if (key === "Hide") {
    hideKeyboard();
    refreshFocus();
    return;
  }
  if (key === "RU" || key === "EN") {
    state.keyboardLanguage = key === "RU" ? "ru" : "en";
    renderKeyboard();
    refreshFocus();
    return;
  }
  if (key === "Enter") {
    if (input.form) {
      input.form.requestSubmit();
    } else {
      hideKeyboard();
      refreshFocus();
    }
    return;
  }
  if (key === "Back") {
    input.value = input.value.slice(0, -1);
  } else if (key === "Clear") {
    input.value = "";
  } else if (key === "Space") {
    input.value += " ";
  } else {
    input.value += key;
  }
  renderKeyboard();
  refreshFocus();
}

function shouldUseKeyboard(input) {
  if (!(input instanceof HTMLInputElement || input instanceof HTMLTextAreaElement)) return false;
  if (input.disabled || input.readOnly) return false;
  if (input.dataset.keyboard === "off") return false;
  if (input instanceof HTMLTextAreaElement) return true;
  return !["button", "checkbox", "color", "file", "hidden", "image", "radio", "range", "reset", "submit"].includes(input.type);
}

function keyboardModeForInput(input) {
  if (input.dataset.keyboard) return input.dataset.keyboard;
  if (input.inputMode === "numeric" || input.type === "number" || input.type === "tel") return "numeric";
  return "text";
}

function bindKeyboardInput(input) {
  if (!shouldUseKeyboard(input) || input.dataset.keyboardBound === "true") return;
  input.dataset.keyboardBound = "true";
  input.addEventListener("focus", () => showKeyboard(input));
  input.addEventListener("click", () => showKeyboard(input));
  input.addEventListener("input", renderKeyboard);
}

document.addEventListener("keydown", (event) => {
  const targetElement = event.target;
  const isTextInput = targetElement instanceof HTMLInputElement || targetElement instanceof HTMLTextAreaElement;
  const isKeyboardOpen = !document.querySelector("#keyboard").hidden;
  if (isTextInput && !event.altKey && !event.ctrlKey && !event.metaKey) {
    if (event.key === "Escape") {
      event.preventDefault();
      if (isKeyboardOpen) {
        hideKeyboard();
        refreshFocus();
      } else {
        targetElement.blur();
        refreshFocus();
      }
      return;
    }
    if (isKeyboardOpen && event.key.startsWith("Arrow")) {
      event.preventDefault();
      moveFocusDirection(event.key.replace("Arrow", "").toLowerCase());
      return;
    }
    return;
  }

  if (event.key.startsWith("Arrow")) {
    event.preventDefault();
    moveFocusDirection(event.key.replace("Arrow", "").toLowerCase());
  }
  if (["Enter", " "].includes(event.key)) {
    const target = state.focusables[state.focusedIndex];
    if (target && shouldUseKeyboard(target)) {
      event.preventDefault();
      showKeyboard(target);
    } else if (target) {
      event.preventDefault();
      target.click();
    }
  }
  if (["Escape", "Backspace"].includes(event.key)) {
    event.preventDefault();
    if (!document.querySelector("#keyboard").hidden) {
      hideKeyboard();
      refreshFocus();
    } else {
      showView("home");
    }
  }
});

document.addEventListener("focusin", (event) => {
  const index = state.focusables.indexOf(event.target);
  if (index >= 0 && index !== state.focusedIndex) {
    state.focusables[state.focusedIndex]?.classList.remove("focus");
    state.focusedIndex = index;
    event.target.classList.add("focus");
  }
  if (shouldUseKeyboard(event.target)) bindKeyboardInput(event.target);
});
document.addEventListener("click", (event) => {
  if (shouldUseKeyboard(event.target)) bindKeyboardInput(event.target);
});
document.querySelectorAll("input, textarea").forEach((input) => {
  bindKeyboardInput(input);
});
document.querySelectorAll("[data-back]").forEach((button) => {
  button.addEventListener("click", () => showView("home"));
});
document.querySelectorAll("[data-home]").forEach((button) => {
  button.addEventListener("click", () => showView("home"));
});
document.querySelector("#youtube-search").addEventListener("submit", searchYouTube);
document.querySelector("#view-approval-form").addEventListener("submit", unlockViewApproval);
document.querySelector("#cancel-view-approval").addEventListener("click", cancelViewApproval);
document.querySelector("#clear-history").addEventListener("click", clearSearchHistory);

async function bootPortal() {
  updateClock();
  window.setInterval(updateClock, 15000);
  renderHomeMedia();
  await loadTiles();
  if (window.location.hash === "#youtube") {
    showView("youtube");
    loadYouTubeStatus();
    loadSearchHistory();
    history.replaceState(null, "", "/");
  }
}

bootPortal();
