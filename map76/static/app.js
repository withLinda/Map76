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
// Keep the same map key across appearances, independent of the UI accents.
const pinColors = ["#ffd056", "#72dafa", "#ff907f", "#adeda1", "#d9afff", "#fff9e9"];
const pinOutline = "#332c21";
const entranceColor = "#87f0cf";
const plotted = new Map(); // Space ID → results on that map.
const pinBatch = 500;
const combinedPageSize = 3000;
let prefix, map, background, landmarks, pinLayer, world, space, context;
let picks = null, trip = null, pinPage = null, selectedPin = null;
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
  const zoom = map.zoomControl.getContainer();
  const zoomRight = zoom.offsetLeft + zoom.offsetWidth;
  const zoomBottom = zoom.offsetTop + zoom.offsetHeight;
  for (const place of context.landmarks) {
    const at = position(place);
    const p = map.latLngToContainerPoint(at);
    const halfWidth = Math.min(place.name.length * 3.7 + 6, 170);
    if (p.x < halfWidth || p.x > size.x - halfWidth || p.y < 14 || p.y > size.y - 14) continue;
    if (p.x - halfWidth < zoomRight + 6 && p.y - 14 < zoomBottom) continue;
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
      className: space.world ? "world-tiles" : "interior-tiles",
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
  action.disabled = plotted.size > 0 && !pinPage;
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
  if (plotted.size) {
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
  plotted.clear();
  trip = selectedPin = pinPage = null;
  byId("pin-detail").replaceChildren();
  showBrowse();
  showSpace(browseSpace());
  overview();
}

function browseSpace() {
  const area = byId("area").value;
  return area === "" ? world : spaces.get(Number(area));
}

function setPicking(active) {
  picks = active ? new Map() : null;
  byId("result-heading").hidden = active;
  byId("selection-actions").hidden = !active;
  updatePickCount();
  if (searchPage) drawResults();
  if (active) {
    if (byId("panel-toggle").offsetHeight) byId("selection-actions").scrollIntoView({block: "start"});
    byId("results-list").querySelector("input")?.focus({preventScroll: true});
  } else {
    const select = byId("select-multiple");
    (select.hidden ? byId("query") : select).focus();
  }
}

function updatePickCount() {
  const show = byId("show-picks");
  show.disabled = !picks?.size;
  show.textContent = picks?.size ? `Show ${count(picks.size)} on map` : "Show on map";
}

function resultCheckbox(item) {
  // A search can return the same base with different locks, labels or spaces.
  const key = JSON.stringify([item.space, item.base, item.lock, item.label]);
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = picks.has(key);
  box.onchange = () => {
    if (box.checked) picks.set(key, item);
    else picks.delete(key);
    updatePickCount();
  };
  return box;
}

function renderResults(data, offset) {
  searchPage = data;
  searchOffset = offset;
  byId("result-range").textContent = data.items.length ? `${count(offset + 1)}–${count(offset + data.items.length)}` : "";
  const status = byId("result-status");
  status.textContent = data.items.length ? "" : byId("query").value.trim()
    ? "No placements match. Try another name or search all spaces."
    : "No placements are recorded in this search area.";
  byId("select-multiple").hidden = !data.items.length;
  drawResults();
  byId("result-pager").hidden = !offset && !data.more;
  byId("results-prev").disabled = offset === 0;
  byId("results-next").disabled = !data.more;
}

function drawResults() {
  const list = byId("results-list");
  list.replaceChildren();
  for (const item of searchPage.items) {
    const row = element(picks ? "label" : "button", "", "result");
    if (picks) row.append(resultCheckbox(item));
    else row.onclick = () => openResults([item], row);
    const copy = element("span", "", "result-copy");
    const total = element("span", count(item.count), "result-count");
    total.setAttribute("aria-label", `${count(item.count)} ${item.count === 1 ? "placement" : "placements"}`);
    copy.append(element("span", item.name, "result-title"), total,
      element("span", spaces.get(item.space).caption, "result-place"));
    const notes = groupNotes(item, true);
    if (notes) copy.append(element("span", notes, "result-extra"));
    if (item.editor !== item.name) copy.append(element("span", item.editor, "result-extra"));
    row.append(copy);
    list.append(row);
  }
}

function search({offset = 0, delay = 0, focusResults = false} = {}) {
  cancel("search");
  clearTimeout(queryTimer);
  searchPage = null;
  byId("select-multiple").hidden = true;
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
    if (focusResults) byId("results-list").querySelector("button, input")?.focus();
  }, () => retryMessage(byId("result-status"), "Search could not load.", () => search({offset, focusResults}))), delay);
}

function resultNotes(group) {
  return [group.editor !== group.name && group.editor, groupNotes(group, true)].filter(Boolean).join(" · ");
}

function drawLegend(groups, shown) {
  const legend = byId("pin-legend");
  legend.hidden = groups.length < 2;
  legend.replaceChildren();
  if (legend.hidden) return;
  for (const group of groups) {
    const row = document.createElement("li");
    const dot = element("span", "", "pin-swatch");
    dot.style.backgroundColor = group.color;
    dot.style.borderColor = pinOutline;
    const title = element("span", group.name);
    const notes = resultNotes(group);
    if (notes) title.append(element("span", notes, "result-extra"));
    const total = count(group.count);
    const amount = shown ? `${count(shown.get(group))} of ${total}` : total;
    row.append(dot, title, element("span", amount, "range"));
    legend.append(row);
  }
}

function showSelection(focusTitle = true) {
  byId("browse").hidden = true;
  byId("selection").hidden = false;
  byId("panel-body").scrollTop = 0;
  const groups = trip ? [] : plotted.get(space.id);
  const single = groups.length === 1 ? groups[0] : null;
  const switchArea = !trip && plotted.size > 1;
  byId("area-switch").hidden = !switchArea;
  byId("selection-kind").textContent = trip ? "OUTDOOR ENTRANCE" : single ? "SELECTED OBJECT" : "ON THIS MAP";
  const title = byId("object-name");
  const name = trip ? "Entrance record" : single ? single.name : `${count(groups.length)} results`;
  title.replaceChildren();
  for (const part of name.split(/(?<=_)/)) {
    title.append(part, document.createElement("wbr"));
  }
  byId("group-space").hidden = switchArea;
  byId("group-space").textContent = trip ? `To ${trip.indoor.caption}` : space.caption;
  byId("group-info").textContent = single ? [
    single.category, `Base ${formId(single.base)}`, single.editor !== single.name && single.editor, groupNotes(single)
  ].filter(Boolean).join(" · ") : "";
  byId("pin-legend").hidden = true;
  if (focusTitle) title.focus({preventScroll: true});
}

function openResults(items, source) {
  previousResult = source;
  resultScroll = byId("panel-body").scrollTop;
  const select = byId("selected-area");
  select.replaceChildren();
  for (const item of items) {
    if (!plotted.has(item.space)) {
      plotted.set(item.space, []);
      select.add(new Option(spaces.get(item.space).caption, item.space));
    }
    const groups = plotted.get(item.space);
    groups.push({...item, color: pinColors[groups.length % pinColors.length]});
  }
  openSelectedArea(true);
}

function openSelectedArea(focusTitle) {
  trip = selectedPin = pinPage = null;
  showSpace(spaces.get(Number(byId("selected-area").value)));
  showSelection(focusTitle);
  loadPins(0);
}

function fetchPins(group, offset, signal, blocks) {
  if (pages) return pages.points(group, offset, signal, blocks);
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

async function readPinPage(groups, total, index, signal) {
  // Spread large selections across pages by slicing each result, so one common
  // object can't fill the entire map before the next result gets a turn.
  const single = groups.length === 1;
  const pageCount = Math.ceil(total / (single ? pinBatch : combinedPageSize));
  const blocks = new Map();
  const shown = new Map();
  const items = [];
  for (const group of groups) {
    const boundary = page => single ? Math.min(page * pinBatch, total) : Math.ceil(page * group.count / pageCount);
    const start = boundary(index), end = boundary(index + 1);
    shown.set(group, end - start);
    for (let offset = start; offset < end; offset += pinBatch) {
      const batch = await fetchPins(group, offset, signal, blocks);
      const size = Math.min(pinBatch, end - offset);
      if (batch.items.length < size) throw new Error("Incomplete pin data.");
      for (const point of batch.items.slice(0, size)) items.push({...point, group});
    }
  }
  return {items, total, index, pageCount, shown};
}

function loadPins(index) {
  const groups = plotted.get(space.id);
  const total = groups.reduce((sum, group) => sum + group.count, 0);
  selectedPin = pinPage = null;
  map.closePopup();
  pinLayer.clearLayers();
  updateDoor();
  byId("pin-detail").replaceChildren();
  byId("pin-status").textContent = "Loading pins…";
  byId("pin-total").textContent = count(total);
  byId("pin-pager").hidden = true;
  drawLegend(groups);
  populatePinSelect([], "Loading…");
  latest("points", signal => readPinPage(groups, total, index, signal), data => {
    pinPage = data;
    renderPinPage(true);
    updateDoor();
  }, () => {
    populatePinSelect([], "Pins unavailable");
    retryMessage(byId("pin-status"), "Pins could not load.", () => loadPins(index));
  });
}

function drawPins(points, doors) {
  pinLayer.clearLayers();
  const dense = !doors && points.length > pinBatch;
  // Don't let the last selected result cover every other color in dense clusters.
  const order = dense ? [...points].sort((a, b) => a.id - b.id) : points;
  for (const point of order) {
    L.circleMarker(position(point), {
      radius: doors ? 9 : dense ? 3 : 7, color: pinOutline, weight: dense ? 1.5 : 2.5,
      fillColor: doors ? entranceColor : point.group.color, fillOpacity: 1, bubblingMouseEvents: false
    }).on("click", () => inspect(point, true, false)).addTo(pinLayer);
  }
}

function populatePinSelect(points, placeholder) {
  const select = byId("pin-select");
  const options = document.createDocumentFragment();
  options.append(new Option(placeholder, ""));
  const combined = !trip && plotted.get(space.id).length > 1;
  let parent = options, previous;
  for (const p of points) {
    if (combined && p.group !== previous) {
      previous = p.group;
      parent = document.createElement("optgroup");
      parent.label = [p.group.name, resultNotes(p.group)].filter(Boolean).join(" · ");
      options.append(parent);
    }
    parent.append(new Option(`${formId(p.id)} · Z ${coordinate(p.z)}`, p.id));
  }
  select.replaceChildren(options);
  select.disabled = !points.length;
}

function renderPinPage(fit) {
  const {items, total, index, pageCount} = pinPage;
  drawLegend(plotted.get(space.id), pageCount > 1 ? pinPage.shown : null);
  drawPins(items, false);
  populatePinSelect(items, "Choose a pin by ID");
  byId("pin-detail").replaceChildren();
  byId("pin-total").textContent = `${count(total)} total`;
  const status = byId("pin-status");
  if (pageCount > 1) {
    status.textContent = `Page ${count(index + 1)} of ${count(pageCount)} · ${count(items.length)} on the map.`;
  } else {
    const message = total === 1 ? "1 pin on the map." : `${count(total)} pins on the map.`;
    status.replaceChildren(element("span", message, "sr-only"));
  }
  byId("pin-pager").hidden = pageCount <= 1;
  byId("pins-prev").disabled = index === 0;
  byId("pins-next").disabled = index + 1 === pageCount;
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
  else if (plotted.get(space.id).length > 1) {
    info.append(element("p", point.group.name));
    const notes = resultNotes(point.group);
    if (notes) info.append(element("p", notes, "metadata"));
  }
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
  if (popup || center) L.popup({
    className: trip && !popup ? "entrance-preview" : "",
    maxWidth: 230, maxHeight: Math.max(80, map.getSize().y - 70), offset: [0, -6], autoPan: popup || !trip
  })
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
byId("query").oninput = () => search({delay: 220});
for (const button of document.querySelectorAll(".examples button")) {
  button.onclick = () => { byId("query").value = button.textContent; search(); };
}
byId("area").onchange = () => { showSpace(browseSpace()); overview(); search(); };
byId("overview").onclick = overview;
byId("results-prev").onclick = () => search({offset: Math.max(0, searchOffset - 50), focusResults: true});
byId("results-next").onclick = () => search({offset: searchOffset + searchPage.items.length, focusResults: true});
byId("select-multiple").onclick = () => setPicking(true);
byId("cancel-picks").onclick = () => setPicking(false);
byId("show-picks").onclick = event => openResults(picks.values(), event.currentTarget);
byId("selected-area").onchange = () => openSelectedArea(false);
byId("back-results").onclick = closeSelection;
byId("pins-prev").onclick = () => loadPins(pinPage.index - 1);
byId("pins-next").onclick = () => loadPins(pinPage.index + 1);
byId("pin-select").onchange = event => {
  if (event.target.value === "") return;
  const points = trip ? trip.doors : pinPage.items;
  inspect(points.find(p => p.id === Number(event.target.value)), false, true);
};
byId("door-action").onclick = () => trip ? returnIndoors() : showEntrance();
start();
