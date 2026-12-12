"use strict";

// Loaded before app.js only in the static site. Pin all reads to the opening snapshot.
window.map76Pages = (() => {
  let version, prefix, worker, sequence = 0;
  let searchDeadline, rejectSearch;

  async function readStatus() {
    const response = await fetch("/status.json", {cache: "no-store"});
    if (!response.ok) throw new Error("The map version could not load.");
    return response.json();
  }

  async function status() {
    const data = await readStatus();
    if (data.format !== "v1" || !/^[a-f0-9]{64}$/.test(data.id)) {
      throw new Error("This map version needs a newer reader. Reload the page.");
    }
    version = data.id;
    prefix = `/maps/v1/${version}`;
    return data;
  }

  async function checkVersion() {
    // A network error should leave the normal retry button available.
    const current = await readStatus().catch(() => null);
    if (!current || (current.format === "v1" && [current.id, current.previous].includes(version))) return;
    const notice = document.getElementById("startup");
    const reload = document.createElement("button");
    reload.textContent = "Reload map";
    reload.onclick = () => location.reload();
    notice.replaceChildren("This map version is no longer available.", reload);
    notice.hidden = false;
  }

  function failSearch() {
    clearTimeout(searchDeadline);
    worker.terminate();
    worker = null;
    rejectSearch(new Error("The search reader could not load."));
  }

  function search(query, area, offset, signal) {
    return new Promise((resolve, reject) => {
      rejectSearch = reject;
      if (!worker) {
        worker = new Worker("/static/search-worker.js");
        worker.onerror = failSearch;
        // One deadline for the worker and index download, even if the query changes.
        searchDeadline = setTimeout(failSearch, 60000);
      }
      const id = ++sequence;
      // Searches supersede each other. Keep the shared download alive while typing.
      signal.addEventListener("abort", () => reject(signal.reason), {once: true});
      worker.onmessage = ({data}) => {
        if (data.id !== id) return;
        clearTimeout(searchDeadline);
        if (data.error) failSearch();
        else resolve(data.result);
      };
      worker.postMessage({id, prefix, query, area: area === null ? null : Number(area), offset});
    });
  }

  async function points({start, count, blockSize}, offset, signal, blocks) {
    const items = [];
    const end = start + Math.min(offset + 500, count);
    const stride = 28; // catalog.POINT: uint32 followed by three float64 values.
    for (let cursor = start + offset; cursor < end;) {
      const block = Math.floor(cursor / blockSize);
      // Several groups or batches on this map page may share a single block.
      if (!blocks.has(block)) {
        const response = await fetch(`${prefix}/pins/${block}.bin`, {signal});
        if (!response.ok) throw new Error("Pin block unavailable.");
        blocks.set(block, new DataView(await response.arrayBuffer()));
      }
      const view = blocks.get(block);
      const limit = Math.min(end, (block + 1) * blockSize);
      for (; cursor < limit; cursor++) {
        const i = (cursor % blockSize) * stride;
        items.push({
          id: view.getUint32(i, true), x: view.getFloat64(i + 4, true),
          y: view.getFloat64(i + 12, true), z: view.getFloat64(i + 20, true)
        });
      }
    }
    return {items, more: offset + items.length < count};
  }

  return {status, get prefix() { return prefix; }, checkVersion, search, points};
})();
