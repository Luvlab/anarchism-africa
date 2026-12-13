'use strict';
// ---------- helpers
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k != null) e.append(k);
  return e;
}
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: r.statusText }));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
async function upload(blob, ext) {
  const r = await fetch('/api/upload?ext=' + ext, { method: 'POST', body: blob });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || 'upload failed');
  return j.asset;
}
const assetURL = a => '/api/asset/' + a;
const isVideo = a => /\.(mp4|mov|webm|mkv|gif)$/i.test(a);
const loadImage = src => new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error('Could not load image')); i.src = src; });
const mkCanvas = (w, h) => { const c = document.createElement('canvas'); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h)); return c; };
const toBlob = (c, type = 'image/png', q) => new Promise(r => c.toBlob(r, type, q));
const extOf = f => (f.name.split('.').pop() || 'png').toLowerCase().replace(/[^a-z0-9]/g, '').slice(0, 5) || 'png';
let toastT;
function toast(msg, bad) { const t = $('#toast'); t.textContent = msg; t.className = 'on' + (bad ? ' bad' : ''); clearTimeout(toastT); toastT = setTimeout(() => t.className = '', bad ? 7000 : 2600); }
async function busy(btn, fn) {
  const label = btn.textContent; btn.disabled = true; btn.textContent = '…';
  try { return await fn(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; btn.textContent = label; }
}
function seg(id, onchange) {
  const root = $(id);
  root.addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    $$('button', root).forEach(x => x.classList.toggle('on', x === b)); onchange(b.dataset.v);
  });
}
function fillSelect(sel, pairs) { sel.replaceChildren(...pairs.map(([v, t]) => el('option', { value: v }, t))); }

// ---------- state
let S = null;                       // /api/state
const modelById = id => S.models.find(m => m.id === id);
const E = { base: null, baseAsset: null, W: 0, H: 0, layers: [], mask: null, ms: 1, view: 'result', tool: 'brush', mode: 'remove', zoom: 1, split: .5, ref: null, drag: null };
const V = { start: null, motion: null };

// ---------- model option controls (resolution, duration, ...)
function renderOpts(box, model) {
  box.replaceChildren(...Object.entries(model?.options || {}).map(([k, vals]) =>
    el('label', {}, k.replace(/_/g, ' '), el('select', { 'data-opt': k }, vals.map(v => el('option', { value: JSON.stringify(v) }, String(v)))))));
}
const readOpts = box => Object.fromEntries($$('[data-opt]', box).map(s => [s.dataset.opt, JSON.parse(s.value)]));

// ---------- jobs
const waiters = new Map();
let lastJobs = '';
async function pollJobs() {
  try {
    const { jobs, spent } = await api('/api/jobs');
    $('#spent').textContent = spent.toFixed(2);
    for (const j of jobs) {
      const w = waiters.get(j.id);
      if (w && (j.status === 'done' || j.status === 'error')) { waiters.delete(j.id); j.status === 'done' ? w.res(j) : w.rej(new Error(j.error)); }
      if (j.kind === 'graph') graphProgress(j);
    }
    const sig = JSON.stringify(jobs.map(j => [j.id, j.status, j.message, j.outputs]));
    if (sig !== lastJobs) { lastJobs = sig; renderJobs(jobs); }
  } catch (e) { /* server gone */ }
  setTimeout(pollJobs, waiters.size ? 900 : 2500);
}
const waitJob = id => new Promise((res, rej) => waiters.set(id, { res, rej }));
function renderJobs(jobs) {
  const list = $('#joblist');
  if (!jobs.length) return;
  list.replaceChildren(...jobs.map(j => {
    const card = el('div', { class: 'job ' + j.status },
      el('div', {}, el('b', {}, j.title), j.cost ? el('span', { class: 'dim' }, '  $' + j.cost) : null),
      el('div', { class: 'st' }, j.status === 'error' ? j.error : j.status + (j.message ? ' · ' + j.message : '')),
      j.meta.prompt ? el('div', { class: 'dim', title: j.meta.prompt }, j.meta.prompt.slice(0, 90)) : null);
    for (const a of j.outputs) {
      card.append(isVideo(a) ? el('video', { src: assetURL(a), controls: true, loop: true, muted: true }) : el('img', { src: assetURL(a), loading: 'lazy' }));
      if (j.meta.tag === 'edit') continue;
      const place = el('select', {}, S.host.placements.map(([v, t]) => el('option', { value: v }, t)));
      const acts = el('div', { class: 'acts' }, place,
        el('button', { onclick: e => busy(e.target, async () => toast((await api('/api/import', { asset: a, placement: place.value })).message || 'Imported')) }, 'Import'));
      if (S.host.verify_modes.length) {
        const vm = el('select', {}, S.host.verify_modes.map(([v, t]) => el('option', { value: v }, t)));
        acts.append(vm, el('button', { title: 'Composite against the original to check registration', onclick: e => busy(e.target, async () => toast((await api('/api/verify', { asset: a, mode: vm.value })).message || 'Done')) }, 'Verify'));
      }
      if (isVideo(a)) acts.append(el('button', { title: 'Find frames the model repeated instead of generating', onclick: e => busy(e.target, async () => {
        const r = await api('/api/scan', { asset: a });
        toast(r.count ? `${r.count} repeated frame(s) of ${r.frames}: ${r.repeated.slice(0, 12).join(', ')}${r.count > 12 ? '…' : ''}. Blend with the original plate over those frames.` : `No repeated frames in ${r.frames}.`, r.count > 0);
      }) }, 'Scan frames'));
      else acts.append(el('button', { onclick: () => setBase(a, true) }, 'Use as base'));
      acts.append(el('a', { href: assetURL(a), download: a }, el('button', {}, 'Save')));
      card.append(acts);
    }
    return card;
  }));
}

// ---------- frame editor
const cv = $('#cv'), ctx = cv.getContext('2d');
function compose() {
  const c = mkCanvas(E.W, E.H), x = c.getContext('2d');
  x.drawImage(E.base, 0, 0, E.W, E.H);
  for (const L of E.layers) if (L.visible) { x.globalAlpha = L.opacity; x.drawImage(L.canvas, L.box.x, L.box.y, L.box.w, L.box.h); }
  x.globalAlpha = 1;
  return c;
}
let compCache = null;
const comp = () => compCache || (compCache = compose());
function changed() { compCache = null; render(); }
function render() {
  $('#empty').hidden = !!E.base;
  if (!E.base) { cv.width = cv.height = 0; return; }
  const stage = $('#stage');
  const fit = Math.min((stage.clientWidth - 2) / E.W, (stage.clientHeight - 2) / E.H);
  const cssW = Math.max(50, E.W * fit * E.zoom), cssH = cssW * E.H / E.W;
  const px = Math.min(E.W, Math.round(cssW * (window.devicePixelRatio || 1)), 4096);
  cv.style.width = cssW + 'px'; cv.style.height = cssH + 'px';
  cv.width = px; cv.height = Math.round(px * E.H / E.W);
  const w = cv.width, h = cv.height;
  if (E.view === 'original') ctx.drawImage(E.base, 0, 0, w, h);
  else if (E.view === 'split') {
    ctx.drawImage(comp(), 0, 0, w, h);
    const sx = Math.round(w * E.split);
    ctx.drawImage(E.base, 0, 0, E.W * E.split, E.H, 0, 0, sx, h);
    ctx.fillStyle = '#f2a33a'; ctx.fillRect(sx - 1, 0, 2, h);
  } else if (E.view === 'diff') {
    const dw = Math.min(w, 1600), dh = Math.round(dw * h / w);
    const a = mkCanvas(dw, dh), b = mkCanvas(dw, dh);
    a.getContext('2d').drawImage(E.base, 0, 0, dw, dh); b.getContext('2d').drawImage(comp(), 0, 0, dw, dh);
    const A = a.getContext('2d').getImageData(0, 0, dw, dh), B = b.getContext('2d').getImageData(0, 0, dw, dh), d = A.data, e = B.data;
    for (let i = 0; i < d.length; i += 4) { d[i] = Math.min(255, Math.abs(d[i] - e[i]) * 6); d[i + 1] = Math.min(255, Math.abs(d[i + 1] - e[i + 1]) * 6); d[i + 2] = Math.min(255, Math.abs(d[i + 2] - e[i + 2]) * 6); }
    a.getContext('2d').putImageData(A, 0, 0);
    ctx.drawImage(a, 0, 0, w, h);
  } else ctx.drawImage(comp(), 0, 0, w, h);
  ctx.globalAlpha = .45; ctx.drawImage(E.mask, 0, 0, w, h); ctx.globalAlpha = 1;
  const d = E.drag;
  if (d && d.pts) {                       // live preview for rect / lasso
    const k = w / E.W; ctx.strokeStyle = '#ff4060'; ctx.lineWidth = 2; ctx.setLineDash([6, 4]); ctx.beginPath();
    if (E.tool === 'rect') { const [p, q] = [d.pts[0], d.pts[d.pts.length - 1]]; ctx.rect(p.x * k, p.y * k, (q.x - p.x) * k, (q.y - p.y) * k); }
    else d.pts.forEach((p, i) => i ? ctx.lineTo(p.x * k, p.y * k) : ctx.moveTo(p.x * k, p.y * k));
    ctx.stroke(); ctx.setLineDash([]);
  }
  $('#dims').textContent = `${E.W} × ${E.H}px · ${E.layers.length} layer(s)`;
}
function imgPoint(e) { const r = cv.getBoundingClientRect(); return { x: (e.clientX - r.left) / r.width * E.W, y: (e.clientY - r.top) / r.height * E.H }; }
const MASK_COLOR = '#ff2850';
function maskCtx(erase) { const m = E.mask.getContext('2d'); m.globalCompositeOperation = erase ? 'destination-out' : 'source-over'; m.fillStyle = m.strokeStyle = MASK_COLOR; return m; }
cv.addEventListener('pointerdown', e => {
  if (!E.base) return;
  cv.setPointerCapture(e.pointerId);
  const p = imgPoint(e); E.drag = { last: p, pts: (E.tool === 'rect' || E.tool === 'lasso') ? [p] : null };
  if (!E.drag.pts) stroke(p, p);
});
cv.addEventListener('pointermove', e => {
  if (!E.drag) return;
  const p = imgPoint(e);
  if (E.drag.pts) E.drag.pts.push(p); else { stroke(E.drag.last, p); E.drag.last = p; }
  render();
});
cv.addEventListener('pointerup', () => {
  const d = E.drag; E.drag = null; if (!d) return;
  if (d.pts && d.pts.length > 1) {
    const m = maskCtx(false), s = E.ms; m.beginPath();
    if (E.tool === 'rect') { const [p, q] = [d.pts[0], d.pts[d.pts.length - 1]]; m.rect(p.x * s, p.y * s, (q.x - p.x) * s, (q.y - p.y) * s); }
    else d.pts.forEach((p, i) => i ? m.lineTo(p.x * s, p.y * s) : m.moveTo(p.x * s, p.y * s));
    m.fill();
  }
  render();
});
function stroke(a, b) {
  const m = maskCtx(E.tool === 'erase'), s = E.ms;
  m.lineWidth = +$('#brush').value * s; m.lineCap = m.lineJoin = 'round';
  m.beginPath(); m.moveTo(a.x * s, a.y * s); m.lineTo(b.x * s + .01, b.y * s + .01); m.stroke();
}
function maskBBox() {
  const w = E.mask.width, h = E.mask.height, d = E.mask.getContext('2d').getImageData(0, 0, w, h).data;
  let x0 = w, y0 = h, x1 = -1, y1 = -1;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (d[(y * w + x) * 4 + 3] > 8) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  if (x1 < 0) return null;
  const s = E.ms; return { x: x0 / s, y: y0 / s, w: (x1 - x0 + 1) / s, h: (y1 - y0 + 1) / s };
}
function padBox(b, f) {
  const pad = Math.max(b.w, b.h) * f, min = Math.min(768, E.W, E.H);
  let w = Math.max(b.w + 2 * pad, min), h = Math.max(b.h + 2 * pad, min);
  w = Math.min(w, E.W); h = Math.min(h, E.H);
  let x = b.x + b.w / 2 - w / 2, y = b.y + b.h / 2 - h / 2;
  x = Math.max(0, Math.min(E.W - w, x)); y = Math.max(0, Math.min(E.H - h, y));
  return { x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) };
}
// selection for a region as a canvas of the given size; mode: 'bw' (white on black), 'soft' (feathered alpha)
function maskRegion(box, w, h, mode, feather = 0) {
  const s = E.ms, shape = mkCanvas(w, h), sx = shape.getContext('2d');
  sx.drawImage(E.mask, box.x * s, box.y * s, box.w * s, box.h * s, 0, 0, w, h);
  sx.globalCompositeOperation = 'source-in'; sx.fillStyle = '#fff'; sx.fillRect(0, 0, w, h);
  const out = mkCanvas(w, h), o = out.getContext('2d');
  if (mode === 'bw') { o.fillStyle = '#000'; o.fillRect(0, 0, w, h); o.drawImage(shape, 0, 0); return out; }
  if (feather > 0) { o.shadowColor = '#fff'; o.shadowBlur = feather; o.drawImage(shape, 0, 0); o.drawImage(shape, 0, 0); o.shadowBlur = 0; }
  o.drawImage(shape, 0, 0);
  return out;
}

const PRESETS = {
  'Golden hour': 'warm low golden-hour sunlight with long soft shadows and a gentle orange rim',
  'Blue hour': 'cool blue-hour dusk light, soft and even, with a faint warm glow from practical lights',
  'Overcast': 'soft diffuse overcast daylight with minimal shadows',
  'Hard noon sun': 'hard high noon sunlight with crisp short shadows and strong contrast',
  'Moonlight': 'cool dim moonlight with deep shadows and silver highlights',
  'Neon night': 'night scene lit by saturated magenta and cyan neon with wet reflections',
  'Studio softbox': 'clean studio softbox key with gentle fill and a neutral background falloff',
  'Firelight': 'warm flickering firelight from a low source with heavy falloff',
  'Foggy dawn': 'pale dawn light diffused through fog with lifted blacks and soft depth haze',
};
function lightText() {
  const az = +$('#az').value, elv = +$('#elv').value;
  const dir = ['the front (camera side)', 'the front right', 'the right', 'behind and to the right', 'directly behind the subject', 'behind and to the left', 'the left', 'the front left'][Math.round(az / 45) % 8];
  const ht = elv < 5 ? 'at horizon level' : elv < 35 ? 'low in the sky' : elv < 65 ? 'at a mid height' : 'high overhead';
  return `key light coming from ${dir}, ${ht}`;
}
function drawSphere() {
  const c = $('#sphere'), x = c.getContext('2d'), R = 30, cx = 36, cy = 36;
  const az = +$('#az').value * Math.PI / 180, e = +$('#elv').value * Math.PI / 180;
  const lx = Math.sin(az) * Math.cos(e), ly = -Math.sin(e), lz = Math.cos(az) * Math.cos(e);
  x.clearRect(0, 0, 72, 72);
  const g = x.createRadialGradient(cx + lx * R * .8, cy + ly * R * .8, 2, cx, cy, R * 1.25);
  const hi = lz >= 0 ? 235 : 235 * (1 + lz) + 30;
  g.addColorStop(0, `rgb(${hi},${hi * .86},${hi * .62})`); g.addColorStop(1, '#0b0c10');
  x.fillStyle = g; x.beginPath(); x.arc(cx, cy, R, 0, 7); x.fill();
  if (lz < 0) { x.strokeStyle = `rgba(255,214,150,${-lz})`; x.lineWidth = 2.5; const a = Math.atan2(ly, lx); x.beginPath(); x.arc(cx, cy, R - 1, a - 1.1, a + 1.1); x.stroke(); }
  $('#lightdesc').textContent = lightText();
}
function buildPrompt(hasSel, hasRef, guide) {
  const t = $('#prompt').value.trim();
  let p;
  if (E.mode === 'remove') p = `Remove ${t || 'the selected object'} from the image. Rebuild what is behind it so lines, surfaces, texture, lighting and grain continue naturally. Change nothing else.`;
  else if (E.mode === 'change') p = `Replace the selected object: ${t || 'match the reference'}. Match the scene's perspective, lighting direction, reflections, shadows and grain. Change nothing else.`;
  else if (E.mode === 'add') p = `Add ${t || 'the referenced element'} to the scene. Give it correct scale, perspective, lighting and a contact shadow so it sits naturally. Change nothing else.`;
  else if (E.mode === 'relight') p = `Relight this image: ${PRESETS[$('#preset').value]}; ${lightText()}. ${t} Keep every object, texture, the composition and the camera exactly the same; change only lighting, shadows, reflections and atmosphere.`;
  else p = t;
  if (guide) p += ' The second image is a guide that marks the target region in solid magenta; edit only that region of the first image and return the first image edited, without any magenta.';
  if (hasRef) p += ' The last image is the reference for the new element: copy its design, color and materials.';
  return p;
}
async function runEdit() {
  if (!E.base) throw new Error('Grab a frame first.');
  const model = modelById($('#model').value);
  const sel = E.mode === 'relight' ? null : maskBBox();
  if (!sel && (E.mode === 'remove' || E.mode === 'change')) throw new Error('Paint a selection over the object first.');
  const ctxv = $('#context').value;
  const box = (!sel || ctxv === 'full') ? { x: 0, y: 0, w: E.W, h: E.H } : padBox(sel, +ctxv);
  const k = Math.min(1, (model.max_side || 4096) / Math.max(box.w, box.h));
  const cw = Math.round(box.w * k), ch = Math.round(box.h * k);
  const crop = mkCanvas(cw, ch); crop.getContext('2d').drawImage(comp(), box.x, box.y, box.w, box.h, 0, 0, cw, ch);
  const images = [await upload(await toBlob(crop), 'png')];
  let mask = null, guide = false;
  if (sel && model.inputs && model.inputs.mask) mask = await upload(await toBlob(maskRegion(box, cw, ch, 'bw')), 'png');
  else if (sel && $('#guide').checked) {
    const g = mkCanvas(cw, ch), gx = g.getContext('2d'); gx.drawImage(crop, 0, 0);
    const m = maskRegion(box, cw, ch, 'soft'), mx = m.getContext('2d'); mx.globalCompositeOperation = 'source-in'; mx.fillStyle = '#ff00ff'; mx.fillRect(0, 0, cw, ch);
    gx.drawImage(m, 0, 0); images.push(await upload(await toBlob(g, 'image/jpeg', .9), 'jpg')); guide = true;
  }
  if (E.ref && E.mode !== 'remove' && E.mode !== 'relight') images.push(E.ref.asset);
  const prompt = buildPrompt(!!sel, images.length > (guide ? 2 : 1), guide);
  const { job } = await api('/api/generate', { model: model.id, prompt, images, mask, params: readOpts($('#opts')), tag: 'edit' });
  const done = await waitJob(job);
  const img = await loadImage(assetURL(done.outputs[0]));
  const patch = mkCanvas(box.w, box.h), px = patch.getContext('2d');
  px.drawImage(img, 0, 0, box.w, box.h);
  if (sel && $('#preserve').checked) { px.globalCompositeOperation = 'destination-in'; px.drawImage(maskRegion(box, box.w, box.h, 'soft', +$('#feather').value * Math.max(1, E.W / 1920)), 0, 0); }
  const name = `${E.mode[0].toUpperCase() + E.mode.slice(1)}: ${($('#prompt').value.trim() || (E.mode === 'relight' ? $('#preset').value : 'selection')).slice(0, 28)}`;
  const L = { name, canvas: patch, box, visible: true, opacity: 1, prompt, model: model.id };
  E.layers.push(L);
  E.mask.getContext('2d').clearRect(0, 0, E.mask.width, E.mask.height);
  renderLayers(); changed();
  L.asset = await upload(await toBlob(patch), 'png');
  saveSession();
}
function renderLayers() {
  $('#layers').replaceChildren(...E.layers.map((L, i) => el('div', { class: 'layer', title: L.prompt },
    el('input', { type: 'checkbox', checked: L.visible, onchange: e => { L.visible = e.target.checked; changed(); saveSession(); } }),
    el('span', { class: 'nm' }, L.name),
    el('button', { title: 'Delete layer', onclick: () => { E.layers.splice(i, 1); renderLayers(); changed(); saveSession(); } }, '×'),
    el('input', { type: 'range', min: 0, max: 100, value: L.opacity * 100, title: 'Opacity', oninput: e => { L.opacity = e.target.value / 100; changed(); }, onchange: saveSession }))));
  if (!E.layers.length) $('#layers').append(el('p', { class: 'dim' }, 'Each generation becomes a layer you can hide, fade or delete. The original frame is never altered.'));
}
async function setBase(asset, fresh) {
  const img = await loadImage(assetURL(asset));
  Object.assign(E, { base: img, baseAsset: asset, W: img.naturalWidth, H: img.naturalHeight });
  E.ms = Math.min(1, 2048 / E.W); E.mask = mkCanvas(E.W * E.ms, E.H * E.ms);
  if (fresh) { E.layers = []; saveSession(); }
  renderLayers(); changed();
}
let saveT;
function saveSession() {
  clearTimeout(saveT);
  saveT = setTimeout(() => api('/api/session?key=' + encodeURIComponent(S.session_key), {
    base: E.baseAsset, layers: E.layers.filter(L => L.asset).map(({ name, asset, box, visible, opacity, prompt, model }) => ({ name, asset, box, visible, opacity, prompt, model })),
  }).catch(() => {}), 400);
}
async function restoreSession() {
  const { session } = await api('/api/session?key=' + encodeURIComponent(S.session_key));
  if (!session || !session.base) return;
  try {
    await setBase(session.base, false);
    for (const L of session.layers || []) {
      const img = await loadImage(assetURL(L.asset)), c = mkCanvas(L.box.w, L.box.h);
      c.getContext('2d').drawImage(img, 0, 0, L.box.w, L.box.h); E.layers.push({ ...L, canvas: c });
    }
    renderLayers(); changed();
  } catch (e) { /* assets were cleaned up; start fresh */ }
}
async function flatten(maxSide, type = 'image/png') {
  if (!E.base) throw new Error('Grab a frame first.');
  let c = comp();
  if (maxSide && Math.max(E.W, E.H) > maxSide) { const k = maxSide / Math.max(E.W, E.H), d = mkCanvas(E.W * k, E.H * k); d.getContext('2d').drawImage(c, 0, 0, d.width, d.height); c = d; }
  return upload(await toBlob(c, type, .95), type === 'image/png' ? 'png' : 'jpg');
}

// ---------- video tab
function showThumb(box, asset) { box.replaceWith(Object.assign(isVideo(asset) ? el('video', { src: assetURL(asset), controls: true, muted: true, loop: true }) : el('img', { src: assetURL(asset) }), { id: box.id, className: 'thumb big' })); }
function setMotion(asset, info, name) {
  V.motion = asset;
  if (!asset) { $('#vmotion').replaceWith(el('div', { id: 'vmotion', class: 'thumb big' }, 'none')); $('#vmotinfo').textContent = ''; return; }
  showThumb($('#vmotion'), asset);
  $('#vmotinfo').textContent = [name, info && info.width ? `${info.width}×${info.height}` : '', info && info.fps ? info.fps + ' fps' : '', info && info.duration ? info.duration.toFixed(2) + ' s' : ''].filter(Boolean).join(' · ');
}
async function runVideo() {
  const model = modelById($('#vmodel').value);
  if (!V.start && !V.motion) throw new Error('Set a start frame or a motion reference.');
  const { job } = await api('/api/generate', { model: model.id, prompt: $('#vprompt').value.trim(), images: V.start ? [V.start] : [], videos: V.motion ? [V.motion] : [], params: readOpts($('#vopts')) });
  toast('Video job queued: watch the Jobs column.');
  return job;
}

// ---------- node studio
const NODE_DEFS = () => ({
  frame: { title: 'Host frame', ins: [], out: 1, params: [['source', S.host.capture_sources]] },
  image: { title: 'Image', ins: [], out: 1, params: [['asset', 'file']] },
  clip: { title: 'Motion clip', ins: [], out: 1, params: [['source', S.host.motion_sources]] },
  prompt: { title: 'Prompt', ins: [], out: 1, params: [['text', 'text']] },
  assistant: { title: 'Prompt assistant', ins: ['prompt', 'image'], out: 1, params: [['mode', ['remove', 'change', 'add', 'relight', 'free', 'video'].map(m => [m, m])]] },
  edit: { title: 'Edit picture', ins: ['image', 'reference', 'prompt'], out: 1, params: [['model', S.models.filter(m => m.kind === 'image').map(m => [m.id, m.label])]] },
  video: { title: 'Video', ins: ['start', 'motion', 'prompt'], out: 1, params: [['model', S.models.filter(m => m.kind === 'video').map(m => [m.id, m.label])]] },
  output: { title: 'Send to host', ins: ['media'], out: 0, params: [['placement', S.host.placements]] },
});
let G = { nodes: [], wires: [] }, pendingOut = null, nid = 1;
function defaultGraph() {
  const n = (type, x, y, params = {}) => ({ id: 'n' + nid++, type, x, y, params });
  const f = n('frame', 30, 30), p = n('prompt', 30, 190, { text: 'Replace the car with a blue sports car' }), a = n('assistant', 280, 150, { mode: 'change' }),
    e = n('edit', 530, 30), c = n('clip', 530, 300), vp = n('prompt', 530, 430, { text: 'Follow the camera move of the reference video; keep the look of the image.' }), v = n('video', 790, 170), o = n('output', 1050, 190);
  G = { nodes: [f, p, a, e, c, vp, v, o], wires: [
    { from: p.id, to: a.id, port: 'prompt' }, { from: f.id, to: a.id, port: 'image' }, { from: f.id, to: e.id, port: 'image' }, { from: a.id, to: e.id, port: 'prompt' },
    { from: e.id, to: v.id, port: 'start' }, { from: c.id, to: v.id, port: 'motion' }, { from: vp.id, to: v.id, port: 'prompt' }, { from: v.id, to: o.id, port: 'media' }] };
}
const saveGraph = () => localStorage.setItem('ff-graph', JSON.stringify(G));
function renderGraph() {
  const root = $('#graph'), defs = NODE_DEFS();
  $$('.node', root).forEach(n => n.remove());
  for (const n of G.nodes) {
    const d = defs[n.type]; if (!d) continue;
    const body = el('div', { class: 'body' });
    for (const port of d.ins) {
      const wired = G.wires.some(w => w.to === n.id && w.port === port);
      body.append(el('div', { class: 'port' }, el('span', { class: 'dot' + (wired ? ' wired' : ''), 'data-in': n.id + ':' + port, onclick: () => {
        if (pendingOut && pendingOut !== n.id) { G.wires = G.wires.filter(w => !(w.to === n.id && w.port === port)); G.wires.push({ from: pendingOut, to: n.id, port }); pendingOut = null; }
        else G.wires = G.wires.filter(w => !(w.to === n.id && w.port === port));
        saveGraph(); renderGraph();
      } }), port));
    }
    for (const [key, spec] of d.params) {
      if (spec === 'text') body.append(el('textarea', { rows: 3, oninput: e => { n.params.text = e.target.value; saveGraph(); } }, n.params.text || ''));
      else if (spec === 'file') body.append(el('label', { class: 'filebtn' }, n.params.asset ? 'Replace image' : 'Choose image', el('input', { type: 'file', accept: 'image/*', onchange: async e => { n.params.asset = await upload(e.target.files[0], extOf(e.target.files[0])); saveGraph(); renderGraph(); } })),
        n.params.asset ? el('div', { class: 'val' }, el('img', { src: assetURL(n.params.asset) })) : null);
      else { if (n.params[key] == null && spec.length) n.params[key] = spec[0][0];
        const s = el('select', { onchange: e => { n.params[key] = e.target.value; saveGraph(); } }, spec.map(([v, t]) => el('option', { value: v, selected: v === n.params[key] }, t))); body.append(s); }
    }
    body.append(el('div', { class: 'val', 'data-val': n.id }));
    const head = el('header', {}, d.title, el('span', { class: 'grow' }), el('button', { class: 'x', onclick: () => { G.nodes = G.nodes.filter(x => x !== n); G.wires = G.wires.filter(w => w.from !== n.id && w.to !== n.id); saveGraph(); renderGraph(); } }, '×'));
    const node = el('div', { class: 'node', style: `left:${n.x}px;top:${n.y}px`, 'data-node': n.id }, head, body,
      d.out ? el('span', { class: 'dot out' + (pendingOut === n.id ? ' hot' : ''), onclick: () => { pendingOut = pendingOut === n.id ? null : n.id; renderGraph(); } }) : null);
    head.addEventListener('pointerdown', e => {
      if (e.target.closest('button')) return;
      const sx = e.clientX - n.x, sy = e.clientY - n.y; head.setPointerCapture(e.pointerId);
      const mv = ev => { n.x = Math.max(0, ev.clientX - sx); n.y = Math.max(0, ev.clientY - sy); node.style.left = n.x + 'px'; node.style.top = n.y + 'px'; drawWires(); };
      head.addEventListener('pointermove', mv);
      head.addEventListener('pointerup', () => { head.removeEventListener('pointermove', mv); saveGraph(); }, { once: true });
    });
    root.append(node);
  }
  drawWires();
}
function drawWires() {
  const root = $('#graph'), r0 = root.getBoundingClientRect(), svg = $('#wires');
  const pos = e => { const r = e.getBoundingClientRect(); return [r.left - r0.left + root.scrollLeft + r.width / 2, r.top - r0.top + root.scrollTop + r.height / 2]; };
  svg.innerHTML = '';
  for (const w of G.wires) {
    const a = $(`[data-node="${w.from}"] .dot.out`, root), b = $(`[data-in="${w.to}:${w.port}"]`, root); if (!a || !b) continue;
    const [x1, y1] = pos(a), [x2, y2] = pos(b), dx = Math.max(40, Math.abs(x2 - x1) / 2);
    const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    p.setAttribute('d', `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`); svg.append(p);
  }
}
function graphProgress(j) {
  for (const [id, v] of Object.entries(j.meta.nodes || {})) {
    const box = $(`[data-val="${id}"]`); if (!box || box.dataset.shown === String(v)) continue;
    box.dataset.shown = String(v);
    if (typeof v === 'string' && /^[a-f0-9]{12}\.[a-z0-9]{2,5}$/.test(v)) box.replaceChildren(isVideo(v) ? el('video', { src: assetURL(v), muted: true, controls: true }) : el('img', { src: assetURL(v) }));
    else box.textContent = v || '';
  }
}

// ---------- init
async function init() {
  S = await api('/api/state');
  const i = S.info || {};
  $('#hostinfo').textContent = [S.host.name, i.project, i.timeline, i.clip].filter(Boolean).join(' · ');
  fillSelect($('#capsrc'), S.host.capture_sources); fillSelect($('#motsrc'), S.host.motion_sources); fillSelect($('#placement'), S.host.placements);
  const ofKind = k => S.models.filter(m => m.kind === k).map(m => [m.id, m.label + (m.est_cost ? `  ~$${m.est_cost}` : m.price_note ? `  (${m.price_note})` : '')]);
  fillSelect($('#model'), ofKind('image')); fillSelect($('#vmodel'), ofKind('video')); fillSelect($('#upmodel'), ofKind('upscale'));
  fillSelect($('#preset'), Object.keys(PRESETS).map(k => [k, k]));
  const syncOpts = () => { renderOpts($('#opts'), modelById($('#model').value)); renderOpts($('#vopts'), modelById($('#vmodel').value)); };
  $('#model').onchange = $('#vmodel').onchange = syncOpts; syncOpts();

  $$('#tabs button').forEach(b => b.onclick = () => {
    $$('#tabs button').forEach(x => x.classList.toggle('on', x === b)); $$('.tab').forEach(t => t.classList.toggle('on', t.id === 'tab-' + b.dataset.tab));
    if (b.dataset.tab === 'nodes') renderGraph(); if (b.dataset.tab === 'frame') render();
  });
  seg('#tool', v => E.tool = v);
  seg('#view', v => { E.view = v; $('#splitrow').hidden = v !== 'split'; render(); });
  const hints = { remove: 'What to remove (optional)', change: 'What it should become', add: 'What to add, and where', relight: 'Extra lighting notes (optional)', free: 'Describe the edit' };
  seg('#mode', v => { E.mode = v; $('#relight').hidden = v !== 'relight'; $('#prompt').placeholder = hints[v]; });
  $('#split').oninput = e => { E.split = e.target.value / 100; render(); };
  $('#zoom').oninput = e => { E.zoom = e.target.value / 100; render(); };
  $('#az').oninput = $('#elv').oninput = drawSphere; drawSphere();
  $('#clearmask').onclick = () => { if (E.mask) { E.mask.getContext('2d').clearRect(0, 0, E.mask.width, E.mask.height); render(); } };
  $('#capture').onclick = e => busy(e.target, async () => setBase((await api('/api/capture', { source: $('#capsrc').value })).asset, true));
  $('#openimg').onchange = async e => { const f = e.target.files[0]; if (f) try { await setBase(await upload(f, extOf(f)), true); } catch (x) { toast(x.message, true); } e.target.value = ''; };
  $('#refimg').onchange = async e => { const f = e.target.files[0]; if (!f) return; const a = await upload(f, extOf(f)); E.ref = { asset: a };
    $('#refthumb').replaceChildren(el('img', { class: 'thumb', src: assetURL(a) }), el('button', { onclick: () => { E.ref = null; $('#refthumb').replaceChildren(); } }, '×')); e.target.value = ''; };
  const small = async () => { const c = comp(), k = Math.min(1, 1280 / Math.max(E.W, E.H)), d = mkCanvas(E.W * k, E.H * k); d.getContext('2d').drawImage(c, 0, 0, d.width, d.height); return d.toDataURL('image/jpeg', .85); };
  $('#assist').onclick = e => busy(e.target, async () => { $('#prompt').value = (await api('/api/assist', { prompt: $('#prompt').value, mode: E.mode, image: E.base ? await small() : null })).prompt; if (E.mode !== 'relight') { $('#mode [data-v=free]').click(); } });
  $('#vassist').onclick = e => busy(e.target, async () => { $('#vprompt').value = (await api('/api/assist', { prompt: $('#vprompt').value, mode: 'video', image: E.base ? await small() : null })).prompt; });
  $('#go').onclick = e => busy(e.target, runEdit);
  $('#send').onclick = e => busy(e.target, async () => toast((await api('/api/import', { asset: await flatten(), placement: $('#placement').value })).message || 'Sent'));
  $('#dl').onclick = e => busy(e.target, async () => { const a = await flatten(); el('a', { href: assetURL(a), download: 'frameforge_' + a }).click(); });
  const useFlat = async () => { V.start = await flatten(modelById($('#vmodel').value).max_side || 2048, 'image/jpeg'); showThumb($('#vstart'), V.start); };
  $('#tovideo').onclick = e => busy(e.target, async () => { await useFlat(); $('#tabs [data-tab=video]').click(); });
  $('#vuseflat').onclick = e => busy(e.target, useFlat);
  $('#upscale').onclick = e => busy(e.target, async () => {
    const m = modelById($('#upmodel').value); if (!m) throw new Error('No upscale model available.');
    const { job } = await api('/api/generate', { model: m.id, prompt: '', images: [await flatten()], params: Object.fromEntries(Object.entries(m.options || {}).map(([k, v]) => [k, v[v.length - 1]])) });
    toast('Upscale queued: use "Use as base" on the result to keep editing at the new size.'); return job;
  });
  $('#vopen').onchange = async e => { const f = e.target.files[0]; if (f) { V.start = await upload(f, extOf(f)); showThumb($('#vstart'), V.start); } e.target.value = ''; };
  $('#vopenclip').onchange = async e => { const f = e.target.files[0]; if (f) setMotion(await upload(f, extOf(f)), null, f.name); e.target.value = ''; };
  $('#vgrab').onclick = e => busy(e.target, async () => { const r = await api('/api/motion_ref', { source: $('#motsrc').value }); setMotion(r.asset, r.info, r.name); });
  $('#vclear').onclick = () => setMotion(null);
  $('#vgo').onclick = e => busy(e.target, runVideo);

  try { G = JSON.parse(localStorage.getItem('ff-graph')) || G; nid = 1 + Math.max(0, ...G.nodes.map(n => +n.id.slice(1) || 0)); } catch (e) { /* keep default */ }
  if (!G.nodes.length) defaultGraph();
  $('#nadd').replaceChildren(...Object.entries(NODE_DEFS()).map(([t, d]) => el('button', { onclick: () => { G.nodes.push({ id: 'n' + nid++, type: t, x: 40 + $('#graph').scrollLeft, y: 40 + $('#graph').scrollTop, params: {} }); saveGraph(); renderGraph(); } }, d.title)));
  $('#nreset').onclick = () => { defaultGraph(); saveGraph(); renderGraph(); };
  $('#nrun').onclick = e => busy(e.target, async () => { $$('[data-val]').forEach(b => { b.textContent = ''; delete b.dataset.shown; });
    await api('/api/graph', { graph: { nodes: G.nodes.map(({ id, type, params }) => ({ id, type, params })), wires: G.wires } }); toast('Graph running: progress shows on each node.'); });

  const c = S.config;
  for (const k of ['fal', 'anthropic', 'gemini']) $('#k-' + k).placeholder = c.keys[k] ? 'saved (leave blank to keep)' : 'not set';
  $('#amodel').value = c.assistant_model || ''; $('#comfyurl').value = c.comfy_url || '';
  $('#wf-image').value = (c.comfy_workflows || {})['comfy-image'] || ''; $('#wf-video').value = (c.comfy_workflows || {})['comfy-video'] || '';
  $('#custom').value = JSON.stringify(c.custom_models || [], null, 2);
  $('#savecfg').onclick = e => busy(e.target, async () => {
    const keys = {}; for (const k of ['fal', 'anthropic', 'gemini']) if ($('#k-' + k).value) keys[k] = $('#k-' + k).value;
    let custom; try { custom = JSON.parse($('#custom').value || '[]'); } catch (x) { throw new Error('Custom models is not valid JSON.'); }
    await api('/api/config', { keys, assistant_model: $('#amodel').value.trim(), comfy_url: $('#comfyurl').value.trim(), custom_models: custom,
      comfy_workflows: { 'comfy-image': $('#wf-image').value.trim(), 'comfy-video': $('#wf-video').value.trim() } });
    $('#cfgmsg').textContent = 'Saved. Reloading…'; setTimeout(() => location.reload(), 500);
  });
  $('#quit').onclick = async () => { if (confirm('Stop the FrameForge panel? Your layers are saved.')) { await api('/api/quit', {}); document.body.innerHTML = '<p style="padding:30px">FrameForge stopped. Relaunch it from the host application.</p>'; } };
  window.addEventListener('resize', render);
  renderLayers(); await restoreSession(); render(); pollJobs();
}
init().catch(e => { document.body.append(el('pre', { style: 'padding:20px;color:#ef6b6b' }, 'FrameForge failed to start: ' + e.message)); });
