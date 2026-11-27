// Scene editor, the workshop: pick a template on the side, drag sources onto each live's canvas,
// move and resize them with snapping, pick shapes and outlines. Changes stay here, undoable, until
// "Enregistrer": only then do the lives that use the template change. Which template is sent is
// chosen above, under the monitor.
// Uses the panel's helpers ($, el, button, call, sync, notify, render, BRANDS, busy, sourceName).

const SNAP = 0.012;  // a dragged edge sticks to a guide within 1.2 % of the canvas
const MIN = 0.05;    // smallest layer side, as a fraction of the canvas
let editId = 0;      // template shown in the editor (not necessarily the one on air)
let draft = null;    // its scenes, edited locally: {live id: [layers]}
let baseline = '';   // the draft before the next change, as JSON: what "undo" goes back to
let pending = 0;     // requests in flight, for the status line
const drafts = {};   // template id -> scenes changed here and not saved yet
let dragging = false;
let selected = null; // {stream, index}
let activeBoard = 0; // live that receives a source clicked in the palette
let railKey = '', boardsKey = '', shownId = -1;
let lastClick = { key: '', at: 0 };  // to tell a double-click on a layer (the nodes are rebuilt between clicks)
const stacks = {};   // template id -> {undo: [json], redo: [json]}
const thumbs = {};   // source id -> {bitmap, version}

const layer = (source, x, y, w, h, extra = {}) =>
  ({ source, x, y, w, h, fit: 'fill', shape: 'rect', style: 'none', color: '#ff3d8b', ...extra });

// Ready-made layouts. r: {main, cam} source ids; a: canvas width / height.
const PRESETS = [
  { name: 'Source principale en plein écran', make: r => [layer(r.main, 0, 0, 1, 1)] },
  { name: 'Caméra en plein écran', make: r => [layer(r.cam, 0, 0, 1, 1)] },
  { name: 'Plein écran et caméra en coin', make: (r, a) => {
      const w = a >= 1 ? 0.26 : 0.46, h = w * a / (16 / 9);
      return [layer(r.main, 0, 0, 1, 1), layer(r.cam, 0.97 - w, 0.96 - h, w, h, { shape: 'round', style: 'neon' })];
    } },
  { name: 'Plein écran et caméra en bulle', make: (r, a) => {
      const w = a >= 1 ? 0.16 : 0.4, h = w * a;
      return [layer(r.main, 0, 0, 1, 1), layer(r.cam, a >= 1 ? 0.03 : 0.3, 0.95 - h, w, h, { shape: 'circle', style: 'gradient' })];
    } },
  { name: 'Deux sources partagées', make: (r, a) => a >= 1
      ? [layer(r.main, 0, 0, 0.5, 1), layer(r.cam, 0.5, 0, 0.5, 1)]
      : [layer(r.main, 0, 0, 1, 0.5), layer(r.cam, 0, 0.5, 1, 0.5)] },
];
// Whole templates: [preset for horizontal lives, preset for vertical lives].
const MODELS = [
  { name: 'Gaming', text: 'Jeu en grand, caméra en coin', presets: [2, 4] },
  { name: 'Bulle', text: 'Jeu en grand, caméra en bulle', presets: [3, 3] },
  { name: 'Discussion', text: 'Caméra en plein écran', presets: [1, 1] },
  { name: 'Duo', text: 'Deux sources partagées', presets: [4, 4] },
  { name: 'Vide', text: 'Canevas vides à composer', presets: null },
];

function roles(s) {
  const main = s.cameras.find(c => c.kind === 'screen') || s.cameras[0];
  const cam = s.cameras.find(c => c.kind === 'camera' && c !== main) || s.cameras.find(c => c !== main) || main;
  return { main: main ? main.id : 1, cam: cam ? cam.id : 1 };
}

const modelScenes = model => Object.fromEntries(state.streams.map(x => {
  const a = x.width / x.height;
  return [x.id, model.presets ? PRESETS[model.presets[a >= 1 ? 0 : 1]].make(roles(state), a) : []];
}));

function showSaved() {
  const unsaved = Boolean(drafts[editId]);
  $('saved').textContent = pending ? 'Enregistrement…' : unsaved ? 'Modifications non enregistrées' : draft ? 'Template enregistré' : '';
  $('saved').classList.toggle('unsaved', unsaved && !pending);
  $('save').disabled = !unsaved || pending > 0;
}

// Sends a change to the server and shows the state it answers with. Returns whether it worked.
async function save(path, body, method = 'POST') {
  let ok = false;
  pending++;
  showSaved();
  try {
    const response = await fetch(path, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
    ok = response.ok;
    pending--;
    if (ok) render(await response.json()); else notify(await response.text());
  } catch (error) {
    pending--;
    notify('CameraPro ne répond plus : relancez start.bat.');
  }
  showSaved();
  return ok;
}

const stack = () => stacks[editId] = stacks[editId] || { undo: [], redo: [] };

// Draw the changed draft and keep it as unsaved work. Each change is one step of the undo history.
function commit(history = true) {
  const now = JSON.stringify(draft);
  if (history && now !== baseline) {
    stack().undo.push(baseline);
    if (stack().undo.length > 100) stack().undo.shift();
    stack().redo.length = 0;
  }
  baseline = now;
  drafts[editId] = draft;
  boardsKey = railKey = '';
  renderRail(state);
  renderBoards(state);
  renderToolbar(state);
  renderHistory();
  showSaved();
}

// "Enregistrer": the template's scenes go to the server; lives using it change now.
async function saveTemplate() {
  if (!draft || !drafts[editId]) return;
  const id = editId, scenes = draft;
  delete drafts[id];  // so the answer's copy becomes the draft
  if (!await save(`/api/templates/${id}`, { scenes })) drafts[id] = scenes;
  railKey = '';
  renderRail(state);
  showSaved();
  $('saved').classList.remove('flash');
  void $('saved').offsetWidth;  // restart the animation
  $('saved').classList.add('flash');
}

function travel(from, to) {
  if (!draft || !stack()[from].length) return;
  stack()[to].push(baseline);
  draft = JSON.parse(stack()[from].pop());
  selected = null;
  commit(false);
}
const undo = () => travel('undo', 'redo');
const redo = () => travel('redo', 'undo');

function renderHistory() {
  $('undo').disabled = !draft || !stack().undo.length;
  $('redo').disabled = !draft || !stack().redo.length;
}

async function createTemplate(model) {
  await save('/api/templates/0', { name: model.name, scenes: modelScenes(model) });
  editId = Math.max(...state.templates.map(t => t.id));
  selected = null;
  render(state);
}

const place = (node, l) => Object.assign(node.style, {
  left: l.x * 100 + '%', top: l.y * 100 + '%', width: l.w * 100 + '%', height: l.h * 100 + '%' });

// A scene as a tiny diagram: the camera in pink, the rest in grey.
function mini(layers, aspect, height) {
  const box = el('span', 'mini'), r = roles(state);
  box.style.height = height + 'px';
  box.style.width = Math.round(height * aspect) + 'px';
  layers.forEach((l, index) => {
    const part = el('i', l.source === r.cam && (r.cam !== r.main || index) ? 'face' : '');
    place(part, l);
    if (l.shape === 'circle') part.style.borderRadius = '50%';
    box.append(part);
  });
  return box;
}

function minis(scenes) {
  const row = el('span', 'minis');
  for (const x of state.streams) row.append(mini(scenes[x.id] || [], x.width / x.height, 34));
  return row;
}

// The side list: saved templates (click to open, one click to put on air) and models to start from.
function renderRail(s) {
  const key = JSON.stringify([s.templates, s.template, editId, drafts, s.streams.map(x => [x.id, x.width, x.height]), s.cameras.map(c => [c.id, c.kind])]);
  if (key === railKey) return;
  railKey = key;
  const rail = $('rail');
  const cards = s.templates.map(t => {
    const card = el('div', 'tpl' + (t.id === editId ? ' current' : '') + (t.id === s.template ? ' air' : ''));
    const open = button('open', undefined, () => { editId = t.id; selected = null; render(state); });
    open.setAttribute('aria-pressed', String(t.id === editId));
    open.append(minis(drafts[t.id] || t.scenes), el('b', '', t.name));
    card.append(open);
    if (t.id === s.template) card.append(el('span', 'on-air', 'À l\'antenne'));
    if (drafts[t.id]) card.append(el('span', 'note', 'Modifications non enregistrées'));
    return card;
  });
  const models = MODELS.map(model => {
    const card = button('tpl model', undefined, () => createTemplate(model));
    card.append(minis(modelScenes(model)), el('b', '', model.name), el('span', 'note', model.text));
    return card;
  });
  rail.replaceChildren(
    el('h3', '', 'Mes templates'),
    ...(cards.length ? cards : [el('p', 'note', 'Aucun pour l\'instant. Choisissez un modèle ci-dessous : il devient un template à vous, modifiable.')]),
    el('h3', '', 'Modèles prêts à l\'emploi'), ...models);
  const has = s.templates.some(t => t.id === editId);
  $('save').hidden = $('rename').hidden = $('remove').hidden = $('undo').hidden = $('redo').hidden = !has;
}

function renderPalette(s) {
  const key = JSON.stringify(s.cameras.map(c => [c.id, c.kind]));
  const palette = $('palette');
  if (palette.dataset.key === key) return;
  palette.dataset.key = key;
  palette.replaceChildren(el('span', '', 'Glissez une source sur un canevas :'), ...s.cameras.map(c => {
    const chip = button('chip-source', sourceName(c), () => addLayer(activeBoard || s.streams[0].id, c.id));
    chip.draggable = true;
    chip.ondragstart = event => event.dataTransfer.setData('text/plain', String(c.id));
    return chip;
  }), el('span', '', 'Suppr : retirer le calque. Ctrl+Z : annuler. Ctrl+S : enregistrer. Double-clic : plein canevas. Maj en redimensionnant : proportions gardées.'));
}

function addLayer(streamId, source, at) {
  if (!draft) return;
  const x = state.streams.find(v => v.id === streamId), c = state.cameras.find(v => v.id === source);
  const layers = draft[streamId] = draft[streamId] || [];
  if (layers.length >= 8) { notify('8 calques au maximum par canevas.'); return; }
  let w = 1, h = 1, px = 0, py = 0;
  if (layers.length) {  // not the first: a smaller box with the source's own proportions, where it was dropped
    w = 0.4;
    h = Math.min(1, w * (x.width / x.height) / (c.width / c.height));
    px = Math.min(Math.max((at ? at.x : 0.5) - w / 2, 0), 1 - w);
    py = Math.min(Math.max((at ? at.y : 0.5) - h / 2, 0), 1 - h);
  }
  layers.push(layer(source, px, py, w, h));
  selected = { stream: streamId, index: layers.length - 1 };
  commit();
}

// Same shapes and outlines as scenes.py draws, at the board's scale.
function dress(node, l, board, x) {
  const k = board.clientWidth / x.width;
  const unit = Math.max(1, Math.max(2, Math.round(Math.min(x.width, x.height) * 0.006)) * k);
  const side = Math.min(l.w * board.clientWidth, l.h * board.clientHeight);
  node.style.borderRadius = (l.shape === 'circle' ? side / 2 : l.shape === 'round' ? side * 0.08 : 0) + 'px';
  node.style.setProperty('--u', unit + 'px');
  node.style.boxShadow = {
    none: 'none', gradient: 'none',
    line: `inset 0 0 0 ${unit}px ${l.color}`,
    neon: `inset 0 0 0 ${unit}px ${l.color}, 0 0 ${unit * 4}px ${l.color}`,
    shadow: `0 0 ${unit * 5}px rgba(0, 0, 0, .75)`,
  }[l.style];
}

function nearest(value, candidates, low, high) {
  let best = [Math.min(Math.max(value, low), high), null];
  let gap = SNAP;
  for (const [target, guide] of candidates) {
    if (target >= low - 1e-9 && target <= high + 1e-9 && Math.abs(target - value) < gap) {
      gap = Math.abs(target - value);
      best = [target, guide];
    }
  }
  return best;
}

// Position of a layer's leading edge when moved: sticks to the canvas edges and centre, and to the other layers.
function snapMove(position, size, others) {
  const candidates = [[0, 0], [1 - size, 1], [0.5 - size / 2, 0.5]];
  for (const [o, s] of others) {
    candidates.push([o, o], [o + s - size, o + s], [o + s, o + s], [o - size, o], [o + s / 2 - size / 2, o + s / 2]);
  }
  return nearest(position, candidates, 0, 1 - size);
}

function snapEdge(position, others, low, high) {
  const candidates = [[0, 0], [1, 1], [0.5, 0.5]];
  for (const [o, s] of others) candidates.push([o, o], [o + s, o + s]);
  return nearest(position, candidates, low, high);
}

function showGuides(board, guides) {
  board.querySelectorAll('.guide').forEach(g => g.remove());
  guides.forEach((at, axis) => {
    if (at === null) return;
    const line = el('i', 'guide ' + (axis ? 'h' : 'v'));
    line.style[axis ? 'top' : 'left'] = `calc(${at * 100}% - ${at === 1 ? 1 : 0}px)`;
    board.append(line);
  });
}

function startDrag(event, x, index, mode) {
  if (event.button) return;
  event.preventDefault();
  event.stopPropagation();
  if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();  // keys go to the canvas
  const node = event.currentTarget, board = node.parentElement, box = board.getBoundingClientRect();
  const layers = draft[x.id], l = layers[index], start = { ...l };
  const others = layers.filter((_, i) => i !== index);
  const reselect = !selected || selected.stream !== x.id || selected.index !== index;
  selected = { stream: x.id, index };
  activeBoard = x.id;
  let moved = false;
  dragging = true;
  node.classList.add('selected');
  node.setPointerCapture(event.pointerId);
  node.onpointermove = move => {
    const dx = (move.clientX - event.clientX) / box.width, dy = (move.clientY - event.clientY) / box.height;
    if (!moved && Math.abs(dx) + Math.abs(dy) < 0.004) return;
    moved = true;
    const guides = [null, null];
    if (mode === 'move') {
      [l.x, guides[0]] = snapMove(start.x + dx, l.w, others.map(o => [o.x, o.w]));
      [l.y, guides[1]] = snapMove(start.y + dy, l.h, others.map(o => [o.y, o.h]));
    } else {
      let x0 = start.x, x1 = start.x + start.w, y0 = start.y, y1 = start.y + start.h;
      const xs = others.map(o => [o.x, o.w]), ys = others.map(o => [o.y, o.h]);
      if (mode.includes('w')) [x0, guides[0]] = snapEdge(x0 + dx, xs, 0, x1 - MIN);
      else [x1, guides[0]] = snapEdge(x1 + dx, xs, x0 + MIN, 1);
      if (mode.includes('n')) [y0, guides[1]] = snapEdge(y0 + dy, ys, 0, y1 - MIN);
      else [y1, guides[1]] = snapEdge(y1 + dy, ys, y0 + MIN, 1);
      if (move.shiftKey) {  // keep the proportions: the height follows the width, within the canvas
        const room = mode.includes('n') ? y1 : 1 - y0;
        const h = Math.min((x1 - x0) * start.h / start.w, room), w = h * start.w / start.h;
        if (mode.includes('w')) x0 = x1 - w; else x1 = x0 + w;
        if (mode.includes('n')) y0 = y1 - h; else y1 = y0 + h;
        guides[1] = null;
      }
      Object.assign(l, { x: x0, y: y0, w: x1 - x0, h: y1 - y0 });
    }
    place(node, l);
    dress(node, l, board, x);
    showGuides(board, guides);
  };
  node.onpointerup = node.onpointercancel = () => {
    node.onpointermove = node.onpointerup = node.onpointercancel = null;
    dragging = false;
    showGuides(board, [null, null]);
    const click = `${x.id}:${index}`, now = performance.now();
    const twice = !moved && lastClick.key === click && now - lastClick.at < 400;
    lastClick = { key: click, at: now };
    if (twice) Object.assign(l, { x: 0, y: 0, w: 1, h: 1 });  // double-click: the layer takes the whole canvas
    if (moved || twice) commit();
    else if (reselect) { boardsKey = ''; renderBoards(state); renderToolbar(state); }
  };
}

function deselect() {
  selected = null;
  boardsKey = '';
  renderBoards(state);
  renderToolbar(state);
}

// Keyboard, wherever the focus is on the page (except while typing in a field).
document.addEventListener('keydown', event => {
  if (!draft || event.target.closest('input, select, textarea') || document.querySelector('dialog[open]')) return;
  const mod = event.ctrlKey || event.metaKey, key = event.key.toLowerCase();
  if (mod && key === 'z' && !event.shiftKey) undo();
  else if (mod && (key === 'y' || key === 'z')) redo();
  else if (mod && key === 's') saveTemplate();
  else if (selected && !mod) {
    const layers = draft[selected.stream], l = layers[selected.index];
    const step = event.shiftKey ? 0.02 : 0.005;
    const moves = { arrowleft: [-step, 0], arrowright: [step, 0], arrowup: [0, -step], arrowdown: [0, step] };
    if (moves[key]) {
      l.x = Math.min(Math.max(l.x + moves[key][0], 0), 1 - l.w);
      l.y = Math.min(Math.max(l.y + moves[key][1], 0), 1 - l.h);
      commit();
    } else if (key === 'delete' || key === 'backspace') {
      layers.splice(selected.index, 1);
      selected = null;
      commit();
    } else if (key === 'escape') deselect();
    else return;
  } else return;
  event.preventDefault();
});

function renderBoards(s) {
  const boards = $('boards');
  const key = JSON.stringify([editId, draft, selected, s.streams.map(x => [x.id, x.name, x.width, x.height, busy(x) && !x.composed]),
    s.cameras.map(c => [c.id, c.kind])]);
  if (key === boardsKey) return;
  boardsKey = key;
  if (!draft) {
    boards.style.gridTemplateColumns = '1fr';
    boards.replaceChildren(el('p', 'hint', 'Un template donne une scène à chaque live : quelles sources, où, avec quel contour. ' +
      'Choisissez un modèle dans la liste de gauche pour commencer, puis arrangez-le ici. ' +
      'Créez-en plusieurs et passez de l\'un à l\'autre pendant le direct.'));
    return;
  }
  boards.style.gridTemplateColumns = s.streams.map(x => `${x.width / x.height}fr`).join(' ');
  boards.classList.toggle('swap', shownId !== editId);  // a short fade when another template is opened
  shownId = editId;
  const r = roles(s);
  boards.replaceChildren(...s.streams.map(x => {
    const column = el('div', 'board-col');
    const head = el('div', 'board-head');
    const mark = el('span', 'mark', x.name[0]);
    mark.style.background = BRANDS[x.name] || 'var(--violet)';
    head.append(mark, el('b', '', x.name), el('span', '', `${x.width} × ${x.height}`));
    const layers = draft[x.id] || [];
    if (busy(x) && !x.composed && layers.length) head.append(el('span', 'warn', 'Relancez ce live pour appliquer la scène.'));
    const board = el('div', 'board');
    board.style.aspectRatio = `${x.width} / ${x.height}`;
    board.setAttribute('role', 'group');
    board.setAttribute('aria-label', `Canevas ${x.name}`);
    board.onpointerdown = () => {
      activeBoard = x.id;
      if (selected) deselect();
    };
    board.ondragover = event => { event.preventDefault(); board.classList.add('drop'); };
    board.ondragleave = () => board.classList.remove('drop');
    board.ondrop = event => {
      event.preventDefault();
      board.classList.remove('drop');
      const box = board.getBoundingClientRect(), source = Number(event.dataTransfer.getData('text/plain'));
      if (source) addLayer(x.id, source, { x: (event.clientX - box.left) / box.width, y: (event.clientY - box.top) / box.height });
    };
    if (!layers.length) board.append(el('p', 'board-empty', 'Glissez une source ici ou choisissez une disposition. Sans calque, ce live montre la source en direct.'));
    const nodes = layers.map((l, index) => {
      const isSelected = selected && selected.stream === x.id && selected.index === index;
      const node = el('div', `layer ${l.style}${isSelected ? ' selected' : ''}`);
      const camera = s.cameras.find(c => c.id === l.source);
      const pic = el('div', 'pic blank');
      const canvas = el('canvas');
      canvas.dataset.source = l.source;
      canvas.dataset.fit = l.fit;
      pic.append(canvas, el('span', 'who', camera ? sourceName(camera) : 'Source retirée'));
      node.append(pic);
      if (isSelected) for (const corner of ['nw', 'ne', 'sw', 'se']) {
        const handle = el('i', 'handle ' + corner);
        handle.dataset.corner = corner;
        node.append(handle);
      }
      place(node, l);
      node.onpointerdown = event => startDrag(event, x, index, event.target.dataset.corner || 'move');
      board.append(node);
      return [node, l];
    });
    const presets = el('div', 'presets');
    const a = x.width / x.height;
    presets.append(el('span', 'note', 'Dispositions :'));
    for (const preset of PRESETS) {
      const pick = button('preset', undefined, () => { draft[x.id] = preset.make(roles(state), a); selected = null; commit(); });
      pick.title = preset.name;
      pick.setAttribute('aria-label', `${preset.name}, sur ${x.name}`);
      pick.append(mini(preset.make(r, a), a, 30));
      presets.append(pick);
    }
    presets.append(button('preset clear', 'Vider', () => { draft[x.id] = []; selected = null; commit(); }));
    column.append(head, board, presets);
    requestAnimationFrame(() => nodes.forEach(([node, l]) => dress(node, l, board, x)));
    return column;
  }));
}

function renderToolbar(s) {
  const l = selected && draft && draft[selected.stream] && draft[selected.stream][selected.index];
  $('toolbar').hidden = !l;
  if (!l) return;
  const source = $('layer-source');
  const key = JSON.stringify(s.cameras.map(c => [c.id, c.kind]));
  if (source.dataset.key !== key) {
    source.dataset.key = key;
    source.replaceChildren(...s.cameras.map(c => new Option(sourceName(c), c.id)));
  }
  source.value = l.source;
  $('layer-fit').value = l.fit;
  $('layer-shape').value = l.shape;
  $('layer-style').value = l.style;
  $('layer-color').value = l.color;
  $('layer-color').disabled = !['line', 'neon'].includes(l.style);
}

function renderEditor(s) {
  if (!s.templates.some(t => t.id === editId)) editId = s.template || (s.templates[0] ? s.templates[0].id : 0);
  const template = s.templates.find(t => t.id === editId);
  for (const id of Object.keys(drafts)) if (!s.templates.some(t => t.id === Number(id))) delete drafts[id];
  if (!dragging) {  // unsaved work wins over the server's copy
    draft = template ? drafts[editId] || structuredClone(template.scenes) : null;
    baseline = JSON.stringify(draft);
  }
  if (selected && !(draft && draft[selected.stream] && draft[selected.stream][selected.index])) selected = null;
  for (const id of Object.keys(thumbs)) {
    if (!s.cameras.some(c => c.id === Number(id) && c.connected)) { thumbs[id].bitmap.close(); delete thumbs[id]; }
  }
  renderRail(s);
  renderPalette(s);
  $('palette').hidden = !draft;
  sync($('transition'), s.settings.transition);
  sync($('transition-ms'), s.settings.transition_ms);
  renderHistory();
  showSaved();
  if (!dragging) { renderBoards(s); renderToolbar(s); }
}

function changeLayer(change) {
  const layers = draft[selected.stream];
  change(layers[selected.index], layers);
  commit();
}
$('layer-source').onchange = event => changeLayer(l => { l.source = Number(event.target.value); });
$('layer-fit').onchange = event => changeLayer(l => { l.fit = event.target.value; });
$('layer-shape').onchange = event => changeLayer(l => { l.shape = event.target.value; });
$('layer-style').onchange = event => changeLayer(l => { l.style = event.target.value; });
$('layer-color').onchange = event => changeLayer(l => { l.color = event.target.value; });
$('layer-front').onclick = () => changeLayer((l, layers) => {
  layers.push(layers.splice(selected.index, 1)[0]);
  selected.index = layers.length - 1;
});
$('layer-back').onclick = () => changeLayer((l, layers) => {
  layers.unshift(layers.splice(selected.index, 1)[0]);
  selected.index = 0;
});
$('layer-fill').onclick = () => changeLayer(l => Object.assign(l, { x: 0, y: 0, w: 1, h: 1 }));
$('layer-delete').onclick = () => changeLayer((l, layers) => { layers.splice(selected.index, 1); selected = null; });

$('undo').onclick = undo;
$('redo').onclick = redo;
$('save').onclick = saveTemplate;
// Leaving the page would lose unsaved templates: let the browser ask first.
window.addEventListener('beforeunload', event => { if (Object.keys(drafts).length) event.preventDefault(); });
$('remove').onclick = async () => {
  await save(`/api/templates/${editId}`, undefined, 'DELETE');
  delete stacks[editId];
  delete drafts[editId];
  editId = 0;
  render(state);
};
$('rename').onclick = () => {
  $('rename-name').value = state.templates.find(t => t.id === editId).name;
  $('rename-dialog').showModal();
};
$('rename-form').onsubmit = () => { save(`/api/templates/${editId}`, { name: $('rename-name').value }); };
$('transition').onchange = $('transition-ms').onchange = () =>
  call('POST', '/api/settings', { transition: $('transition').value, transition_ms: Number($('transition-ms').value) });

// Live pictures inside the layers: the server sends small JPEGs of each connected source.
function watchThumbs() {
  const socket = new WebSocket(`ws://${location.host}/api/thumbs`);
  socket.binaryType = 'arraybuffer';
  socket.onmessage = async event => {
    const id = new Uint8Array(event.data, 0, 1)[0];
    const bitmap = await createImageBitmap(new Blob([event.data.slice(1)], { type: 'image/jpeg' }));
    const version = thumbs[id] ? thumbs[id].version + 1 : 1;
    if (thumbs[id]) thumbs[id].bitmap.close();
    thumbs[id] = { bitmap, version };
  };
  socket.onclose = () => setTimeout(watchThumbs, 2000);
}
watchThumbs();

setInterval(() => {
  if (document.hidden) return;
  for (const canvas of document.querySelectorAll('.layer canvas')) {
    const thumb = thumbs[canvas.dataset.source], w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.parentElement.classList.toggle('blank', !thumb);
    if (!thumb || !w || !h) continue;
    const key = `${thumb.version}:${w}x${h}:${canvas.dataset.fit}`;
    if (canvas.dataset.drawn === key) continue;
    canvas.dataset.drawn = key;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = w * ratio;
    canvas.height = h * ratio;
    // "faces" is drawn like "fill" here: the moving zoom only shows on the monitor above
    const scale = (canvas.dataset.fit === 'fit' ? Math.min : Math.max)(canvas.width / thumb.bitmap.width, canvas.height / thumb.bitmap.height);
    const dw = thumb.bitmap.width * scale, dh = thumb.bitmap.height * scale;
    const context = canvas.getContext('2d');
    context.fillStyle = '#000';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(thumb.bitmap, (canvas.width - dw) / 2, (canvas.height - dh) / 2, dw, dh);
  }
}, 100);

if (state) renderEditor(state);
