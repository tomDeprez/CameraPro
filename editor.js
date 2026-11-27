// Scene editor: drag sources onto each live's canvas, move and resize them with snapping,
// pick shapes and outlines. Uses the panel's helpers ($, el, button, notify, render, BRANDS, busy, sourceName).

const SNAP = 0.012;  // a dragged edge sticks to a guide within 1.2 % of the canvas
const MIN = 0.05;    // smallest layer side, as a fraction of the canvas
let editId = 0;      // template shown in the editor (not necessarily the one on air)
let draft = null;    // its scenes, edited locally: {live id: [layers]}
let pending = 0;     // saves in flight: the server's copy is older than the draft until they land
let dragging = false;
let selected = null; // {stream, index}
let activeBoard = 0; // live that receives a source clicked in the palette
let tabsKey = '', boardsKey = '';
let lastClick = { key: '', at: 0 };  // to tell a double-click on a layer (the nodes are rebuilt between clicks)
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
const STARTERS = [
  { name: 'Gaming', text: 'Le jeu en grand, la caméra en coin. En vertical : jeu en haut, caméra en bas.', presets: [2, 4] },
  { name: 'Discussion', text: 'La caméra en plein écran partout.', presets: [1, 1] },
  { name: 'Duo', text: 'Deux sources côte à côte, empilées en vertical.', presets: [4, 4] },
  { name: 'Vide', text: 'Des canevas vides à composer vous-même.', presets: null },
];

function roles(s) {
  const main = s.cameras.find(c => c.kind === 'screen') || s.cameras[0];
  const cam = s.cameras.find(c => c.kind === 'camera' && c !== main) || s.cameras.find(c => c !== main) || main;
  return { main: main ? main.id : 1, cam: cam ? cam.id : 1 };
}

async function save(path, body, method = 'POST') {
  pending++;
  try {
    const response = await fetch(path, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
    pending--;
    if (response.ok) render(await response.json()); else notify(await response.text());
  } catch (error) {
    pending--;
    notify('CameraPro ne répond plus : relancez start.bat.');
  }
}

function commit() {
  boardsKey = '';
  renderBoards(state);
  renderToolbar(state);
  return save(`/api/templates/${editId}`, { scenes: draft });
}

async function createTemplate(starter) {
  const r = roles(state), scenes = {};
  for (const x of state.streams) {
    const a = x.width / x.height;
    scenes[x.id] = starter.presets ? PRESETS[starter.presets[a >= 1 ? 0 : 1]].make(r, a) : [];
  }
  await save('/api/templates/0', { name: starter.name, scenes });
  editId = Math.max(...state.templates.map(t => t.id));
  selected = null;
  render(state);
}

function renderTabs(s) {
  const key = JSON.stringify([s.templates.map(t => [t.id, t.name]), s.template, editId]);
  if (key === tabsKey) return;
  tabsKey = key;
  const tabs = s.templates.map(t => {
    const tab = button('tab' + (t.id === s.template ? ' air' : ''), undefined, () => { editId = t.id; selected = null; render(state); });
    tab.setAttribute('aria-pressed', String(t.id === editId));
    tab.append(el('span', 'lamp bad'), t.name, ...(t.id === s.template ? [el('span', '', '(à l\'antenne)')] : []));
    return tab;
  });
  const menu = el('details', 'menu');
  menu.append(el('summary', 'tab', 'Nouveau template'));
  const list = el('div', 'menu-list');
  for (const starter of STARTERS) {
    const item = button('', undefined, () => { menu.open = false; createTemplate(starter); });
    item.append(el('b', '', starter.name), el('span', '', starter.text));
    list.append(item);
  }
  menu.append(list);
  $('tabs').replaceChildren(...tabs, menu);
  const has = s.templates.some(t => t.id === editId);
  $('air').hidden = $('rename').hidden = $('remove').hidden = !has;
  $('air').classList.toggle('stop', editId === s.template);
  $('air').textContent = editId === s.template ? 'Retirer de l\'antenne' : 'Passer à l\'antenne';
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
  }), el('span', '', 'Double-clic sur un calque : plein canevas. Maj pendant le redimensionnement : proportions gardées.'));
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

const place = (node, l) => Object.assign(node.style, {
  left: l.x * 100 + '%', top: l.y * 100 + '%', width: l.w * 100 + '%', height: l.h * 100 + '%' });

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
  const node = event.currentTarget, board = node.parentElement, box = board.getBoundingClientRect();
  const layers = draft[x.id], l = layers[index], start = { ...l };
  const others = layers.filter((_, i) => i !== index);
  const reselect = !selected || selected.stream !== x.id || selected.index !== index;
  selected = { stream: x.id, index };
  activeBoard = x.id;
  board.focus({ preventScroll: true });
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

function boardKeys(event, x) {
  if (!selected || selected.stream !== x.id) return;
  const layers = draft[x.id], l = layers[selected.index];
  const step = event.shiftKey ? 0.02 : 0.005;
  const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
  if (moves[event.key]) {
    l.x = Math.min(Math.max(l.x + moves[event.key][0], 0), 1 - l.w);
    l.y = Math.min(Math.max(l.y + moves[event.key][1], 0), 1 - l.h);
  } else if (event.key === 'Delete' || event.key === 'Backspace') {
    layers.splice(selected.index, 1);
    selected = null;
  } else if (event.key === 'Escape') {
    selected = null;
    boardsKey = '';
    renderBoards(state);
    renderToolbar(state);
    return;
  } else return;
  event.preventDefault();
  commit();
}

function renderBoards(s) {
  const boards = $('boards');
  const key = JSON.stringify([editId, draft, selected, s.streams.map(x => [x.id, x.name, x.width, x.height, busy(x) && !x.composed]),
    s.cameras.map(c => [c.id, c.kind])]);
  if (key === boardsKey) return;
  boardsKey = key;
  if (!draft) {
    boards.style.gridTemplateColumns = '1fr';
    const starters = el('div', 'starters');
    for (const starter of STARTERS) {
      const card = button('starter', undefined, () => createTemplate(starter));
      card.append(el('b', '', starter.name), el('span', '', starter.text));
      starters.append(card);
    }
    boards.replaceChildren(el('p', 'hint', 'Un template donne une scène à chaque live : quelles sources, où, avec quel contour. ' +
      'Créez-en plusieurs et changez-en pendant le direct. Commencez par un modèle :'), starters);
    return;
  }
  boards.style.gridTemplateColumns = s.streams.map(x => `${x.width / x.height}fr`).join(' ');
  const r = roles(s);
  boards.replaceChildren(...s.streams.map(x => {
    const column = el('div', 'board-col');
    const head = el('div', 'board-head');
    const mark = el('span', 'mark', x.name[0]);
    mark.style.setProperty('--brand', BRANDS[x.name] || 'var(--violet)');
    mark.style.background = BRANDS[x.name] || 'var(--violet)';
    head.append(mark, el('b', '', x.name), el('span', '', `${x.width} × ${x.height}`));
    const layers = draft[x.id] || [];
    if (busy(x) && !x.composed && layers.length) head.append(el('span', 'warn', 'Relancez ce live pour appliquer la scène.'));
    const board = el('div', 'board');
    board.style.aspectRatio = `${x.width} / ${x.height}`;
    board.tabIndex = 0;
    board.setAttribute('aria-label', `Canevas ${x.name}. Flèches : déplacer le calque sélectionné. Suppr : le retirer.`);
    board.onkeydown = event => boardKeys(event, x);
    board.onpointerdown = () => {
      activeBoard = x.id;
      if (selected) { selected = null; boardsKey = ''; renderBoards(state); renderToolbar(state); }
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
    for (const preset of PRESETS) {
      const made = preset.make(r, a);
      const pick = button('preset', undefined, () => { draft[x.id] = preset.make(roles(state), a); selected = null; commit(); });
      pick.title = preset.name;
      pick.setAttribute('aria-label', `${preset.name}, sur ${x.name}`);
      const mini = el('span', 'mini');
      mini.style.width = 30 * a + 'px';
      for (const l of made) {
        const box = el('i', l.source === r.cam && made.length > 1 || preset === PRESETS[1] ? 'cam' : '');
        place(box, l);
        if (l.shape === 'circle') box.style.borderRadius = '50%';
        mini.append(box);
      }
      pick.append(mini);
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
  if (!dragging && !pending) draft = template ? structuredClone(template.scenes) : null;
  if (selected && !(draft && draft[selected.stream] && draft[selected.stream][selected.index])) selected = null;
  for (const id of Object.keys(thumbs)) {
    if (!s.cameras.some(c => c.id === Number(id) && c.connected)) { thumbs[id].bitmap.close(); delete thumbs[id]; }
  }
  renderTabs(s);
  renderPalette(s);
  $('palette').hidden = !draft;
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

$('air').onclick = () => save(`/api/templates/${editId === state.template ? 0 : editId}/air`);
$('remove').onclick = async () => {
  await save(`/api/templates/${editId}`, undefined, 'DELETE');
  editId = 0;
  render(state);
};
$('rename').onclick = () => {
  const template = state.templates.find(t => t.id === editId);
  $('rename-name').value = template.name;
  $('rename-dialog').showModal();
};
$('rename-form').onsubmit = () => { save(`/api/templates/${editId}`, { name: $('rename-name').value }); };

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
    const scale = (canvas.dataset.fit === 'fill' ? Math.max : Math.min)(canvas.width / thumb.bitmap.width, canvas.height / thumb.bitmap.height);
    const dw = thumb.bitmap.width * scale, dh = thumb.bitmap.height * scale;
    const context = canvas.getContext('2d');
    context.fillStyle = '#000';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(thumb.bitmap, (canvas.width - dw) / 2, (canvas.height - dh) / 2, dw, dh);
  }
}, 100);

if (state) renderEditor(state);
