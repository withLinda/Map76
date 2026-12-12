"use strict";

let catalog, latest;

// SQLite LIKE folds ASCII only. Wildcards in user text are literal.
const fold = value => (value ?? "").replace(/[A-Z]/g, c => c.toLowerCase());

async function load(prefix) {
  const response = await fetch(`${prefix}/search.bin`);
  if (!response.ok) throw new Error("Search index unavailable.");
  const stream = response.body.pipeThrough(new DecompressionStream("gzip"));
  const data = await new Response(stream).json();
  for (const entity of Object.values(data.entities)) {
    entity.push(fold(entity[0]), fold(entity[1]));
  }
  return data;
}

function matches(field, words) {
  let position = 0;
  for (const word of words) {
    const i = field.indexOf(word, position);
    if (i < 0) return false;
    position = i + word.length;
  }
  return true;
}

function search({entities, groups, blockSize}, {query, area, offset}) {
  const words = fold(query).split(/\s+/).filter(Boolean);
  const items = [];
  for (const [space, base, lock, label, count, start] of groups) {
    if (area !== null && area !== space) continue;
    const [name, editor, category, foldedName, foldedEditor] = entities[base];
    if (words.length && !matches(foldedName, words) && !matches(foldedEditor, words)
        && !(label && matches(fold(label), words))) continue;
    if (offset > 0) {
      offset--;
      continue;
    }
    if (items.length === 50) return {items, more: true};
    items.push({space, base, lock, label, count, start, blockSize, name: name || editor, editor, category});
  }
  return {items, more: false};
}

self.onmessage = async ({data}) => {
  const {id, prefix} = data;
  latest = id;
  try {
    catalog ??= load(prefix);
    const index = await catalog;
    if (latest === id) self.postMessage({id, result: search(index, data)});
  } catch (error) {
    if (latest !== id) return;
    catalog = null;
    self.postMessage({id, error: error.message});
  }
};
