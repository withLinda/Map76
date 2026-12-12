"use strict";

const byId = (id) => document.getElementById(id);
const pages = window.map76Pages;
const count = (n) => n.toLocaleString("en-US");
const formId = (n) => n.toString(16).toUpperCase().padStart(8, "0");
const coordinate = (n) => n.toFixed(2);
const imageBounds = window.L?.latLngBounds([[-256, 0], [0, 256]]);
const backgroundOptions = {bounds: imageBounds, noWrap: true, minZoom: -4, minNativeZoom: 0};
const spaces = new Map();
const requests = new Map();
let prefix, map, background, landmarks, pinLayer, world, space, context;
let group = null, trip = null, pinPage = null, selectedPin = null;
let searchPage, searchOffset = 0, queryTimer, previousResult;
let resultScroll = 0, inOverview = false;

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function json(url, signal) {
  const response = await fetch(url, { signal });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status}).`);
  return body;
}

function cancel(key) {
  requests.get(key)?.abort();
  requests.delete(key);
}

// Only the current search, context or placement request may change its view.
async function latest(key, load, success, failure) {
  cancel(key);
  const request = new AbortController();
  requests.set(key, request);
  try {
    const data = await load(request.signal);
    if (!request.signal.aborted) success(data);
  } catch (error) {
    if (!request.signal.aborted) {
      failure(error);
      pages?.checkVersion();
    }
  } finally {
    if (requests.get(key) === request) requests.delete(key);
  }
}

function retryMessage(target, text, action) {
  const retry = element("button", "Try again");
  retry.onclick = action;
  target.replaceChildren(document.createTextNode(text + " "), retry);
}

function position(point) {
  const scale = 4096 / space.range;
  return map.unproject([2048 + (point.x - space.cx) * scale, 2048 - (point.y - space.cy) * scale], 4);
}

// Grid labels give the game coordinates of each tile's upper left corner.
const CoordinateGrid = window.L?.GridLayer.extend({
  createTile({x, y, z}) {
    const size = this.options.space.range / 2 ** z;
    const {cx, cy, range} = this.options.space;
    const gx = cx - range / 2 + x * size;
    const gy = cy + range / 2 - y * size;
    return element("div", `X ${Math.round(gx)} · Y ${Math.round(gy)}`, "grid-tile");
  }
});

function drawGrid(note) {
  if (background) background.remove();
  background = new CoordinateGrid({...backgroundOptions, space}).addTo(map);
  byId("surface").textContent = "Coordinate grid";
  byId("surface").title = note;
  byId("map-kind").textContent = `${space.world ? "OUTDOORS" : "INTERIOR"} / ${note}`;
}

function overview() {
  map.invalidateSize();
  map.fitBounds(imageBounds, {animate: false});
  inOverview = true;
}

function updateArtStatus() {
  if (!(background instanceof L.TileLayer)) return;
  const name = space.world ? "Illustrated map" : "Interior map";
  let status = name;
  if (!imageBounds.contains(map.getCenter())) status = "Map center is outside the artwork";
  else if (background.isLoading()) status = `Loading ${name.toLowerCase()}…`;
  const surface = byId("surface");
  if (surface.textContent !== status) surface.textContent = status;
}

function drawLandmarks() {
  landmarks.clearLayers();
  if (!space?.world || !context) return;
  const occupied = [];
  const size = map.getSize();
  for (const place of context.landmarks) {
    const at = position(place);
    const p = map.latLngToContainerPoint(at);
    const halfWidth = Math.min(place.name.length * 3.7 + 6, 170);
    if (p.x < halfWidth || p.x > size.x - halfWidth || p.y < 14 || p.y > size.y - 14) continue;
    if (occupied.some(other => Math.abs(other.y - p.y) < 52 && Math.abs(other.x - p.x) < other.w + halfWidth + 38)) continue;
    occupied.push({x: p.x, y: p.y, w: halfWidth});
    L.marker(at, {
      interactive: false, keyboard: false, pane: "labelPane",
      icon: L.divIcon({className: "landmark", html: element("span", place.name), iconSize: [0, 0]})
    }).addTo(landmarks);
  }
}

function loadContext() {
  context = null;
  const error = byId("context-error");
  updateDoor();
  const path = `${prefix}/context/${space.id}${pages ? ".json" : ""}`;
  latest("context", signal => json(path, signal), data => {
    context = data;
    error.hidden = true;
    // Keep two well-known reference points readable in crowded overview views.
    const primary = (p) => Number(p.name === "Vault 76" || p.name === "Foundation");
    context.landmarks.sort((a, b) => primary(b) - primary(a));
    drawLandmarks();
    updateDoor();
  }, () => {
    error.hidden = false;
    retryMessage(error, space.world ? "Landmarks could not load." : "Entrances could not load.", loadContext);
    updateDoor();
  });
}

function showSpace(next) {
  map.closePopup();
  pinLayer.clearLayers();
  if (space?.id === next.id) {
    updateDoor();
    return;
  }
  space = next;
  context = null;
  byId("context-error").hidden = true;
  landmarks.clearLayers();
  if (background) background.remove();
  byId("map-title").textContent = space.caption;
  byId("map-kind").textContent = space.world ? "WORLD MAP / OUTDOORS" : "CELL MAP / INTERIOR";
  map.setView(imageBounds.getCenter(), Math.min(3, map.getBoundsZoom(imageBounds, true)), {animate: false});
  if (space.image) {
    byId("surface").removeAttribute("title");
    const layer = L.tileLayer(`${prefix}/tiles/${space.id}/{z}/{x}/{y}.jpg`, {
      ...backgroundOptions, maxZoom: 6, maxNativeZoom: 4,
      ...(pages && !space.world ? {tileSize: 1024, minNativeZoom: 2} : {})
    });
    background = layer;
    layer.on("loading load", updateArtStatus);
    layer.on("tileerror", () => {
      if (background === layer) {
        drawGrid("Map image could not load");
        pages?.checkVersion();
      }
    });
    layer.addTo(map);
    updateArtStatus();
  } else {
    drawGrid("Background unavailable");
  }
  loadContext();
}

function updateDoor() {
  const bar = byId("door-bar");
  const action = byId("door-action");
  if (trip) {
    bar.hidden = false;
    byId("door-message").textContent = `Entrance to ${trip.indoor.caption}`;
    action.textContent = "Return indoors";
    action.hidden = false;
    action.disabled = false;
    return;
  }
  bar.hidden = space.world || !byId("context-error").hidden;
  if (!context) {
    action.hidden = true;
    byId("door-message").textContent = "Checking for outdoor entrances…";
    return;
  }
  if (space.world) return;
  const total = context.entrances.length;
  byId("door-message").textContent = total
    ? `${count(total)} direct outdoor ${total === 1 ? "entrance" : "entrances"}`
    : "No direct outdoor entrance is recorded for this space.";
  action.hidden = !total;
  action.disabled = Boolean(group && !pinPage);
  action.textContent = "Show entrance";
}

function showEntrance() {
  const doors = context.entrances;
  map.invalidateSize();
  trip = {indoor: space, doors, center: map.getCenter(), zoom: map.getZoom(), pin: selectedPin};
  const first = doors[0];
  selectedPin = null;
  showSpace(spaces.get(first.space));
  showSelection();
  drawPins(doors, true);
  populatePinSelect(doors, "Choose a door by ID");
  byId("pin-status").textContent = "Choose a door to see its outside position.";
  byId("pin-total").textContent = `${count(doors.length)} doors`;
  byId("pin-pager").hidden = true;
  inspect(first, false, true);
  updateDoor();
}

function returnIndoors() {
  const saved = trip;
  trip = null;
  selectedPin = null;
  showSpace(saved.indoor);
  if (group) {
    showSelection();
    renderPinPage(false);
    if (saved.pin) inspect(saved.pin, false, false);
  } else {
    showBrowse();
  }
  // Measure the restored panel, heading and door bar before applying the saved view.
  map.invalidateSize();
  map.setView(saved.center, saved.zoom, {animate: false});
  byId("door-action").focus({preventScroll: true});
}

function previewValue(value) {
  if (value.length <= 64) return value;
  const chars = Array.from(value);
  return chars.length <= 64 ? value : chars.slice(0, 44).join("") + "…" + chars.slice(-12).join("");
}

function groupNotes(item, preview = false) {
  const notes = [];
  for (const [key, label] of [["lock", "Lock"], ["label", "Label"]]) {
    const value = item[key] ?? "unset";
    if (value !== "") notes.push(`${label}: ${preview ? previewValue(value) : value}`);
  }
  return notes.join(" · ");
}

function showBrowse() {
  byId("browse").hidden = false;
  byId("selection").hidden = true;
  if (previousResult?.isConnected) {
    byId("panel-body").scrollTop = resultScroll;
    previousResult.focus({preventScroll: true});
    previousResult.scrollIntoView({block: "nearest", inline: "nearest"});
  }
}

function closeSelection() {
  cancel("points");
  group = trip = selectedPin = pinPage = null;
  byId("pin-detail").replaceChildren();
  showBrowse();
  showSpace(browseSpace());
  overview();
}

function browseSpace() {
  const area = byId("area").value;
  return area === "" ? world : spaces.get(Number(area));
}

function renderResults(data, offset) {
  searchPage = data;
  searchOffset = offset;
  byId("result-range").textContent = data.items.length ? `${count(offset + 1)}–${count(offset + data.items.length)}` : "";
  const status = byId("result-status");
  status.textContent = data.items.length ? "" : byId("query").value.trim()
    ? "No placements match. Try another name or search all spaces."
    : "No placements are recorded in this search area.";
  const list = byId("results-list");
  list.replaceChildren();
  for (const item of data.items) {
    const row = element("button", "", "result");
    const total = element("span", count(item.count), "result-count");
    total.setAttribute("aria-label", `${count(item.count)} ${item.count === 1 ? "placement" : "placements"}`);
    row.append(element("span", item.name, "result-title"), total,
      element("span", spaces.get(item.space).caption, "result-place"));
    const notes = groupNotes(item, true);
    if (notes) row.append(element("span", notes, "result-extra"));
    if (item.editor !== item.name) row.append(element("span", item.editor, "result-extra"));
    row.onclick = () => {
      previousResult = row;
      resultScroll = byId("panel-body").scrollTop;
      openGroup(item);
    };
    list.append(row);
  }
  byId("result-pager").hidden = !offset && !data.more;
  byId("results-prev").disabled = offset === 0;
  byId("results-next").disabled = !data.more;
}

function search(offset = 0, delay = 0) {
  cancel("search");
  clearTimeout(queryTimer);
  byId("result-status").textContent = "Searching…";
  byId("result-range").textContent = "";
  byId("results-list").replaceChildren();
  byId("result-pager").hidden = true;
  const params = new URLSearchParams({q: byId("query").value.trim(), offset});
  if (byId("area").value) params.set("space", byId("area").value);
  const load = signal => pages
    ? pages.search(params.get("q"), params.get("space"), offset, signal)
    : json(`${prefix}/search/v2?${params}`, signal);
  queryTimer = setTimeout(() => latest("search", load, data => {
    renderResults(data, offset);
    if (offset) byId("results-list").firstElementChild?.focus();
  }, () => retryMessage(byId("result-status"), "Search could not load.", () => search(offset))), delay);
}

function showSelection() {
  byId("browse").hidden = true;
  byId("selection").hidden = false;
  byId("panel-body").scrollTop = 0;
  byId("selection-kind").textContent = trip ? "OUTDOOR ENTRANCE" : "SELECTED OBJECT";
  const title = byId("object-name");
  title.replaceChildren();
  for (const part of (trip ? "Entrance record" : group.name).split(/(?<=_)/)) {
    title.append(part, document.createElement("wbr"));
  }
  byId("group-space").textContent = trip ? `To ${trip.indoor.caption}` : space.caption;
  byId("group-info").textContent = trip ? "" : [
    group.category, `Base ${formId(group.base)}`, group.editor !== group.name && group.editor, groupNotes(group)
  ].filter(Boolean).join(" · ");
  byId("object-name").focus({preventScroll: true});
}

function openGroup(item) {
  group = item;
  trip = selectedPin = pinPage = null;
  showSpace(spaces.get(item.space));
  showSelection();
  loadPins(0);
}

function fetchPins(offset, signal) {
  if (pages) return pages.points(group, offset, signal);
  const params = new URLSearchParams({space: group.space, base: group.base, offset});
  if (typeof group.group === "string") {
    params.set("group", group.group);
  } else {
    for (const key of ["lock", "label"]) {
      if (group[key] !== null) params.set(key, group[key]);
    }
  }
  return json(`${prefix}/points?${params}`, signal);
}

function loadPins(offset) {
  selectedPin = pinPage = null;
  map.closePopup();
  pinLayer.clearLayers();
  updateDoor();
  byId("pin-detail").replaceChildren();
  byId("pin-status").textContent = "Loading pins…";
  byId("pin-total").textContent = count(group.count);
  byId("pin-pager").hidden = true;
  populatePinSelect([], "Loading…");
  latest("points", signal => fetchPins(offset, signal), data => {
    pinPage = {...data, offset};
    renderPinPage(true);
    updateDoor();
  }, () => {
    populatePinSelect([], "Pins unavailable");
    retryMessage(byId("pin-status"), "Pins could not load.", () => loadPins(offset));
  });
}

function drawPins(points, doors) {
  pinLayer.clearLayers();
  for (const point of points) {
    L.circleMarker(position(point), {
      radius: doors ? 9 : 7, color: "#332c21", weight: 2.5,
      fillColor: doors ? "#87f0cf" : "#ffd056", fillOpacity: 1, bubblingMouseEvents: false
    }).on("click", () => inspect(point, true, false)).addTo(pinLayer);
  }
}

function populatePinSelect(points, placeholder) {
  const select = byId("pin-select");
  select.replaceChildren(new Option(placeholder, ""));
  for (const p of points) select.add(new Option(`${formId(p.id)} · Z ${coordinate(p.z)}`, p.id));
  select.disabled = !points.length;
}

function renderPinPage(fit) {
  const {items, more, offset} = pinPage;
  drawPins(items, false);
  populatePinSelect(items, "Choose a pin by ID");
  byId("pin-detail").replaceChildren();
  byId("pin-total").textContent = `${count(group.count)} total`;
  byId("pin-status").textContent = items.length
    ? `Showing ${count(offset + 1)}–${count(offset + items.length)} of ${count(group.count)} on the map.`
    : "No enabled pins are recorded for this group.";
  byId("pin-pager").hidden = !offset && !more;
  byId("pins-prev").disabled = offset === 0;
  byId("pins-next").disabled = !more;
  if (fit && items.length) {
    map.invalidateSize();
    map.fitBounds(L.latLngBounds(items.map(position)), {padding: [28, 28], maxZoom: 4, animate: false});
  }
  if (items.length === 1) inspect(items[0], false, false);
}

function inspect(point, popup, center) {
  selectedPin = point;
  byId("pin-select").value = String(point.id);
  const title = trip ? `Door ${formId(point.id)}` : `Pin ${formId(point.id)}`;
  const info = element("div", "");
  info.append(element("strong", title));
  if (trip) info.append(element("p", `Entrance to ${trip.indoor.caption}`));
  const values = element("dl", "", "detail-grid");
  for (const [name, value] of [["X", point.x], ["Y", point.y], ["Height (Z)", point.z]]) {
    values.append(element("dt", name), element("dd", coordinate(value)));
  }
  info.append(values);
  byId("pin-detail").replaceChildren(info);
  if (center) {
    map.invalidateSize();
    map.setView(position(point), Math.max(map.getZoom(), 3), {animate: false});
  }
  map.closePopup();
  if (popup || center) L.popup({maxWidth: 230, offset: [0, -6], autoPan: popup})
    .setLatLng(position(point)).setContent(info.cloneNode(true)).openOn(map);
}

function enableTrackpadPinch() {
  const surface = map.getContainer();
  const active = {passive: false};
  let wheelRemainder = 0, lastWheelTime = -Infinity, gestureStartZoom = null;

  function zoomAround(event, target) {
    const bounded = Math.max(map.getMinZoom(), Math.min(map.getMaxZoom(), target));
    const step = map.options.zoomSnap;
    const zoom = Math.round(bounded / step) * step;
    if (zoom !== map.getZoom()) {
      map.setZoomAround(map.mouseEventToContainerPoint(event), zoom, {animate: false});
    }
    return bounded - zoom;
  }

  // Chromium sends a trackpad pinch as pixel wheel deltas with ctrlKey set.
  // Keep small deltas across frames instead of treating them as mouse-wheel ticks.
  surface.addEventListener("wheel", event => {
    if (!event.ctrlKey || event.deltaMode !== WheelEvent.DOM_DELTA_PIXEL) return;
    event.preventDefault();
    event.stopImmediatePropagation(); // Leaflet handles only the ordinary wheel.
    if (gestureStartZoom !== null) return;
    if (event.timeStamp - lastWheelTime > 250) wheelRemainder = 0;
    lastWheelTime = event.timeStamp;
    const delta = -event.deltaY * Math.LOG2E / 100;
    wheelRemainder = zoomAround(event, map.getZoom() + wheelRemainder + delta);
  }, {capture: true, passive: false});

  // Desktop Safari reports cumulative scale. On touchscreens Leaflet already
  // tracks the two contacts, so leave those gestures to the touch handler.
  let touching = false;
  for (const type of ["touchstart", "touchend", "touchcancel"]) {
    surface.addEventListener(type, event => { touching = event.touches.length > 0; },
      {passive: true, capture: true});
  }
  surface.addEventListener("gesturestart", event => {
    if (touching) return;
    event.preventDefault();
    gestureStartZoom = map.getZoom();
  }, active);
  surface.addEventListener("gesturechange", event => {
    if (gestureStartZoom === null || touching) return;
    event.preventDefault();
    if (event.scale > 0 && Number.isFinite(event.scale)) {
      zoomAround(event, gestureStartZoom + Math.log2(event.scale));
    }
  }, active);
  surface.addEventListener("gestureend", event => {
    if (gestureStartZoom !== null) event.preventDefault();
    gestureStartZoom = null;
  }, active);
}

function initializeMap() {
  map = L.map("map", {
    crs: L.CRS.Simple, minZoom: backgroundOptions.minZoom, maxZoom: 6, zoomSnap: .25, zoomDelta: 1,
    preferCanvas: true, renderer: L.canvas({tolerance: 6}), attributionControl: false
  });
  enableTrackpadPinch();
  map.createPane("labelPane").style.zIndex = 350;
  map.getPane("labelPane").style.pointerEvents = "none";
  landmarks = L.layerGroup().addTo(map);
  pinLayer = L.layerGroup().addTo(map);
  map.on("moveend resize", drawLandmarks);
  map.on("moveend resize", updateArtStatus);
  map.on("movestart", () => { inOverview = false; });
  map.on("zoomend", () => { byId("zoom-level").textContent = `Zoom ${map.getZoom()}`; });
  new ResizeObserver(() => {
    if (inOverview) overview();
    else map.invalidateSize(); // Leaflet pans by the size delta to keep the same geographic center.
  }).observe(byId("map"));
}

async function start() {
  try {
    if (byId("static-source") && !pages) throw new Error("The map reader could not load.");
    const status = pages ? await pages.status() : await json("/api/status");
    if (!status.ready) throw new Error("No ready map. An operator can run python -m map76.update.");
    if (!window.L) throw new Error("The map library could not load.");
    prefix = pages ? pages.prefix : `/api/${status.id}`;
    const rows = await json(prefix + (pages ? "/spaces.json" : "/spaces"));
    world = rows.find(s => s.world && s.editor.toLowerCase() === "appalachia");
    if (!world) throw new Error("No world map found. An operator can run python -m map76.update.");
    const names = new Set();
    const duplicates = new Set();
    for (const s of rows) {
      if (names.has(s.name)) duplicates.add(s.name);
      names.add(s.name);
    }
    for (const s of rows) {
      s.caption = s.name || s.editor;
      if (duplicates.has(s.name)) s.caption += ` · ${formId(s.id)}`;
      spaces.set(s.id, s);
      byId("area").add(new Option(s.caption, s.id));
    }
    const version = element("a", `Release ${status.release}`);
    version.href = `https://github.com/AHeroicLlama/Mappalachia/releases/tag/${encodeURIComponent(status.release)}`;
    byId("versions").append(version, ` · Game ${status.gameVersion}`);
    byId("guide-version").append(" · ", version.cloneNode(true), ` · Game ${status.gameVersion}`);
    initializeMap();
    showSpace(browseSpace());
    byId("startup").hidden = true;
    for (const control of document.querySelectorAll("#search-form :disabled, #overview")) control.disabled = false;
    search();
  } catch (error) {
    byId("map-title").textContent = "Map unavailable";
    byId("result-status").textContent = "The index is unavailable.";
    byId("startup").setAttribute("role", "alert");
    retryMessage(byId("startup"), error.message || "The map could not load.", () => location.reload());
  }
}

byId("about-open").onclick = () => byId("guide").showModal();
byId("panel-toggle").onclick = () => {
  const closed = document.querySelector(".panel").classList.toggle("collapsed");
  byId("panel-toggle").textContent = closed ? "Show panel" : "Hide panel";
  byId("panel-toggle").setAttribute("aria-expanded", String(!closed));
  map?.invalidateSize();
};
byId("search-form").onsubmit = event => { event.preventDefault(); search(); };
byId("query").oninput = () => search(0, 220);
for (const button of document.querySelectorAll(".examples button")) {
  button.onclick = () => { byId("query").value = button.textContent; search(); };
}
byId("area").onchange = () => { showSpace(browseSpace()); overview(); search(); };
byId("overview").onclick = overview;
byId("results-prev").onclick = () => search(Math.max(0, searchOffset - 50));
byId("results-next").onclick = () => search(searchOffset + searchPage.items.length);
byId("back-results").onclick = closeSelection;
byId("pins-prev").onclick = () => loadPins(Math.max(0, pinPage.offset - 500));
byId("pins-next").onclick = () => loadPins(pinPage.offset + pinPage.items.length);
byId("pin-select").onchange = event => {
  if (event.target.value === "") return;
  const points = trip ? trip.doors : pinPage.items;
  inspect(points.find(p => p.id === Number(event.target.value)), false, true);
};
byId("door-action").onclick = () => trip ? returnIndoors() : showEntrance();
start();
