'use strict';
/* AB 测试 icon 报告生成器 · 前端（原生 JS，支持单条与批量生成） */

const $ = (id) => document.getElementById(id);
const MODE_NAMES = { local: '本地', ai: 'AI', local_then_ai: '本地优先，失败用 AI' };
const ROLE_NAMES = ['原始 icon', '图标 1', '图标 2'];
const NUM_RE = /^[+\-−]?\d+(\.\d+)?%?$/;
const normNum = (v) => String(v ?? '').trim().replace('−', '-').replace('%', '').replace(/^\+/, '');
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const state = {
  meta: null,
  aiAvailable: false,
  tasks: [],
  focusedId: null,
  nextId: 1,
  busy: false,
};

/* ---------------- 通用工具 ---------------- */
async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  if (res.status === 401) { location.href = '/login'; throw new Error('未登录'); }
  let data = null;
  try { data = await res.json(); } catch (_) { /* 非 JSON */ }
  if (!res.ok) {
    const msg = (data && data.detail)
      ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
      : `HTTP ${res.status}`;
    throw new Error(msg);
  }
  return data;
}
const postJSON = (url, body) => api(url, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

function shanghaiToday() {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(new Date());
}

function loadImage(src) {
  return new Promise((ok, fail) => {
    const im = new Image();
    im.onload = () => ok(im);
    im.onerror = fail;
    im.src = src;
  });
}

async function copyText(text, btn, defaultLabel = '一键复制') {
  if (!text) return;
  let ok = false;
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(text); ok = true; } catch (_) { ok = false; }
  }
  if (!ok) {
    const ta = document.createElement('textarea');
    ta.value = text; ta.setAttribute('readonly', '');
    ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select(); ta.setSelectionRange(0, text.length);
    try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
    document.body.removeChild(ta);
  }
  btn.textContent = ok ? '已复制' : '复制失败，请手动选择';
  setTimeout(() => { btn.textContent = defaultLabel; }, 1500);
}

/* ---------------- 标签页切换 ---------------- */
document.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach((x) => x.classList.toggle('active', x === b));
  $('tab-main').hidden = b.dataset.tab !== 'main';
  $('tab-settings').hidden = b.dataset.tab !== 'settings';
  if (b.dataset.tab === 'settings') loadSettings();
}));

/* ---------------- 任务模型 ---------------- */
function createTask(file = null) {
  const id = state.nextId++;
  const t = {
    id,
    game: '',
    date: $('globalDate').value || shanghaiToday(),
    dateCustom: false,
    file: null,
    previewUrl: null,
    token: null,
    img: null,
    boxes: [],
    rows: [],
    method: 'local',
    edited: false,
    recognized: false,
    recognizing: false,
    errors: [],
    notes: [],
    calc: null,
    selected: -1,
    addMode: false,
    canvasOpen: false,
    scale: 1,
    calcTimer: null,
    calcSeq: 0,
    el: null,
  };
  state.tasks.push(t);
  state.focusedId = id;
  mountTaskCard(t);
  if (file) assignFileToTask(t, file);
  refreshAllLabelsAndButtons();
  return t;
}

function removeTask(id) {
  const idx = state.tasks.findIndex((x) => x.id === id);
  if (idx < 0) return;
  const t = state.tasks[idx];
  if (t.previewUrl) URL.revokeObjectURL(t.previewUrl);
  if (t.el) t.el.remove();
  state.tasks.splice(idx, 1);
  if (!state.tasks.length) {
    createTask();
    return;
  }
  if (state.focusedId === id) {
    state.focusedId = state.tasks[Math.max(0, idx - 1)].id;
  }
  refreshAllLabelsAndButtons();
  updateAlgo2Summary();
}

function setFocus(id) {
  state.focusedId = id;
  state.tasks.forEach((t) => t.el && t.el.classList.toggle('focused', t.id === id));
}

function validateFile(f) {
  if (!/^image\/(png|jpeg|webp)$/.test(f.type)) return '只支持 png / jpg / webp 格式图片';
  const maxMb = state.meta?.max_upload_mb || 20;
  if (f.size > maxMb * 1024 * 1024) return `文件超过 ${maxMb} MB 上限`;
  return null;
}

function assignFileToTask(t, f) {
  const err = validateFile(f);
  if (err) {
    $('globalStatus').textContent = err;
    return false;
  }
  if (t.previewUrl) URL.revokeObjectURL(t.previewUrl);
  t.file = f;
  t.previewUrl = URL.createObjectURL(f);
  t.token = null;
  t.img = null;
  t.boxes = [];
  t.rows = [];
  t.recognized = false;
  t.edited = false;
  t.errors = [];
  t.notes = [];
  t.calc = null;
  t.selected = -1;
  t.addMode = false;
  t.canvasOpen = false;
  renderTaskDrop(t);
  renderTaskResult(t);
  refreshAllLabelsAndButtons();
  updateAlgo2Summary();
  $('globalStatus').textContent = '';
  return true;
}

function importFiles(files, preferredTask = null) {
  const list = [...files].filter((f) => f && f.type.startsWith('image/'));
  if (!list.length) return;
  list.forEach((f, i) => {
    let target = null;
    if (i === 0 && preferredTask && (!preferredTask.file || list.length === 1)) {
      target = preferredTask;
    } else {
      target = state.tasks.find((t) => !t.file) || createTask();
    }
    assignFileToTask(target, f);
    setFocus(target.id);
  });
}

/* ---------------- 任务卡片 DOM 渲染与绑定 ---------------- */
function mountTaskCard(t) {
  const card = document.createElement('div');
  card.className = 'task-card';
  card.dataset.tid = t.id;
  card.innerHTML = `
    <div class="task-head">
      <div class="task-title">
        <span class="task-index" data-idx>#1</span>
        <span data-head-name>未命名游戏</span>
        <span class="tag neutral" data-badge>待上传</span>
      </div>
      <div class="task-head-actions">
        <button type="button" class="btn sm" data-act="rec-one" hidden>单独识别</button>
        <button type="button" class="btn sm danger-ghost" data-act="del" title="移除此条">移除</button>
      </div>
    </div>

    <div class="task-fields">
      <label class="field">
        <span class="label-title">游戏名 <span class="req">*</span></span>
        <input type="text" data-in="game" placeholder="例如：示例游戏" maxlength="80">
      </label>
      <label class="field">
        <span class="label-title">日期</span>
        <input type="date" data-in="date">
      </label>
    </div>

    <div class="drop" data-drop tabindex="0">
      <input type="file" data-file accept="image/png,image/jpeg,image/webp" multiple hidden>
      <div class="drop-body" data-drop-body></div>
    </div>

    <div class="task-result" data-result hidden>
      <div class="row between">
        <div class="row" style="margin:0">
          <span class="tag" data-method></span>
          <button type="button" class="btn sm" data-act="toggle-canvas">调整 icon 框</button>
          <button type="button" class="btn sm" data-act="re-ai" hidden>用 AI 重新识别</button>
        </div>
        <span class="muted small" data-box-summary></span>
      </div>

      <div data-msgs></div>

      <div class="canvas-panel" data-canvas-panel hidden>
        <div class="row" style="margin-top:0">
          <button type="button" class="btn sm" data-act="add-box">新增框</button>
          <button type="button" class="btn sm" data-act="del-box" disabled>删除选中框</button>
          <span class="muted small">拖动框移动位置，拖右下角调整大小；点「新增框」后在图上拖画</span>
        </div>
        <div class="canvasWrap"><canvas data-canvas></canvas></div>
      </div>

      <div class="result-split" style="margin-top:12px">
        <div>
          <h3 style="margin-top:0">裁出的 icon</h3>
          <div class="thumbs" data-thumbs></div>
        </div>
        <div>
          <h3 style="margin-top:0">Performance 读数与得分</h3>
          <table class="data">
            <thead><tr><th>行</th><th>左 L</th><th>右 R</th><th>x（算法 1）</th></tr></thead>
            <tbody data-rows></tbody>
          </table>
          <p class="conclusion-line">结论：<b data-conclusion>—</b></p>
          <div class="algo2">
            <div class="row between" style="margin:0">
              <span class="small muted">算法 2（不写入 Word）</span>
              <button type="button" class="btn sm" data-act="copy-algo2">一键复制</button>
            </div>
            <pre data-algo2></pre>
          </div>
        </div>
      </div>
    </div>
  `;

  t.el = card;
  $('taskList').appendChild(card);

  const q = (sel) => card.querySelector(sel);
  q('[data-in="date"]').value = t.date;

  card.addEventListener('pointerdown', () => setFocus(t.id));

  q('[data-in="game"]').addEventListener('input', (e) => {
    t.game = e.target.value;
    q('[data-head-name]').textContent = t.game.trim() || '未命名游戏';
    refreshAllLabelsAndButtons();
    updateAlgo2Summary();
  });

  q('[data-in="date"]').addEventListener('change', (e) => {
    t.date = e.target.value;
    t.dateCustom = true;
  });

  const drop = q('[data-drop]');
  const fileInp = q('[data-file]');
  renderTaskDrop(t);
  drop.addEventListener('click', (e) => {
    setFocus(t.id);
    drop.focus();
    if (e.target.closest('[data-pick-file]')) {
      fileInp.click();
    }
  });
  drop.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      fileInp.click();
    }
  });
  fileInp.addEventListener('change', (e) => {
    if (e.target.files.length) importFiles(e.target.files, t);
    fileInp.value = '';
  });
  ['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', (e) => {
    if (e.dataTransfer.files.length) importFiles(e.dataTransfer.files, t);
  });

  q('[data-act="del"]').addEventListener('click', () => removeTask(t.id));
  q('[data-act="rec-one"]').addEventListener('click', () => recognizeSingleTask(t));
  q('[data-act="re-ai"]').addEventListener('click', () => recognizeSingleTask(t, 'ai'));
  q('[data-act="toggle-canvas"]').addEventListener('click', () => {
    t.canvasOpen = !t.canvasOpen;
    syncCanvasPanel(t);
  });
  q('[data-act="add-box"]').addEventListener('click', () => {
    if (t.boxes.length >= 3 && !t.addMode) return;
    t.addMode = !t.addMode;
    drawTaskCanvas(t);
  });
  q('[data-act="del-box"]').addEventListener('click', () => {
    if (t.selected < 0) return;
    t.boxes.splice(t.selected, 1);
    t.selected = -1;
    t.edited = true;
    syncRowsToBoxes(t);
    drawTaskCanvas(t);
    renderTaskThumbs(t);
    renderTaskRows(t);
    updateTaskMethodTag(t);
    recalcTask(t);
  });
  q('[data-act="copy-algo2"]').addEventListener('click', (e) => {
    copyText(q('[data-algo2]').textContent, e.currentTarget, '一键复制');
  });

  bindTaskCanvas(t, q('[data-canvas]'));
  setFocus(t.id);
}

function renderTaskDrop(t) {
  const drop = t.el.querySelector('[data-drop]');
  const body = t.el.querySelector('[data-drop-body]');
  if (!t.file) {
    drop.classList.remove('has-file');
    body.innerHTML = `
      <div class="drop-empty">
        <div class="drop-hint">点此区域聚焦后直接按 <b>Ctrl/⌘+V</b> 粘贴截图，或拖入图片</div>
        <button type="button" class="btn sm" data-pick-file>选择文件</button>
      </div>
    `;
    return;
  }
  drop.classList.add('has-file');
  body.innerHTML = `
    <img class="drop-thumb" src="${t.previewUrl}" alt="">
    <div class="drop-meta">
      <div class="drop-name">${esc(t.file.name || '粘贴的截图')}</div>
      <div class="drop-tip">${(t.file.size / 1024).toFixed(0)} KB · 点此区域可按 Ctrl/⌘+V 粘贴覆盖，或拖入替换</div>
    </div>
    <button type="button" class="btn sm" data-pick-file>更换图片</button>
  `;
}

function updateTaskMethodTag(t) {
  const m = t.edited ? '手动调整' : (t.method === 'ai' ? 'AI 识别' : '本地识别');
  t.el.querySelector('[data-method]').textContent = m;
}

function syncRowsToBoxes(t) {
  const n = Math.max(0, Math.min(2, t.boxes.length - 1));
  while (t.rows.length < n) t.rows.push({ left: '', right: '' });
  t.rows.length = n;
}

function isTaskReadyToGenerate(t) {
  if (!t.recognized || !t.token) return false;
  if (!(t.boxes.length === 2 || t.boxes.length === 3)) return false;
  if (t.rows.length !== t.boxes.length - 1) return false;
  return t.rows.every((r) => NUM_RE.test(String(r.left).trim()) && NUM_RE.test(String(r.right).trim()));
}

function updateTaskBadge(t) {
  const badge = t.el.querySelector('[data-badge]');
  const recOne = t.el.querySelector('[data-act="rec-one"]');
  recOne.hidden = !t.file || state.tasks.length <= 1;
  recOne.disabled = state.busy || t.recognizing;

  badge.className = 'tag';
  if (t.recognizing) {
    badge.textContent = '识别中…';
  } else if (!t.file) {
    badge.classList.add('neutral');
    badge.textContent = '待上传';
  } else if (!t.recognized) {
    badge.classList.add('neutral');
    badge.textContent = '待识别';
  } else if (isTaskReadyToGenerate(t) && !t.errors.length) {
    badge.classList.add('ok');
    badge.textContent = t.boxes.length === 3 ? '双 icon · 就绪' : '单 icon · 就绪';
  } else if (isTaskReadyToGenerate(t)) {
    badge.classList.add('warn');
    badge.textContent = '已修正 · 就绪';
  } else {
    badge.classList.add('err');
    badge.textContent = '需手动补全';
  }
}

function refreshAllLabelsAndButtons() {
  const multi = state.tasks.length > 1;
  state.tasks.forEach((t, i) => {
    t.el.querySelector('[data-idx]').textContent = `#${i + 1}`;
    t.el.querySelector('[data-act="del"]').hidden = !multi;
    updateTaskBadge(t);
  });

  const withFile = state.tasks.filter((t) => t.file);
  const ready = state.tasks.filter((t) => isTaskReadyToGenerate(t));

  const btnRec = $('btnRecognizeAll');
  btnRec.disabled = state.busy || withFile.length === 0;
  btnRec.textContent = withFile.length > 1 ? `一键识别全部 (${withFile.length})` : '识别';

  const btnGen = $('btnGenerateAll');
  btnGen.disabled = state.busy || ready.length === 0;
  btnGen.textContent = ready.length > 1 ? `一键生成并打包 (${ready.length} 份 ZIP)` : '生成 Word';

  $('btnClearDone').hidden = !(state.tasks.length > 1 || withFile.length > 0);
}

/* ---------------- 识别流程 ---------------- */
async function recognizeSingleTask(t, overrideMode = null) {
  if (!t.file && !(overrideMode === 'ai' && t.token)) return;
  t.recognizing = true;
  refreshAllLabelsAndButtons();
  try {
    let data;
    if (overrideMode === 'ai' && t.token) {
      data = await postJSON('/api/recognize_ai', { token: t.token });
    } else {
      const fd = new FormData();
      fd.append('file', t.file, t.file.name || 'paste.png');
      const m = overrideMode || $('mode').value;
      if (m) fd.append('mode', m);
      data = await api('/api/recognize', { method: 'POST', body: fd });
    }
    await applyRecognition(t, data);
  } catch (e) {
    t.recognized = true;
    t.errors = ['识别请求失败：' + e.message];
    t.notes = [];
    renderTaskResult(t);
  } finally {
    t.recognizing = false;
    refreshAllLabelsAndButtons();
    updateAlgo2Summary();
  }
}

async function applyRecognition(t, data) {
  if (t.token !== data.token || !t.img) {
    t.img = await loadImage(`/api/upload/${data.token}`);
  }
  t.token = data.token;
  t.method = data.method;
  t.edited = false;
  t.recognized = true;
  state.aiAvailable = data.ai_available;
  t.boxes = (data.icons || []).map((i) => i.box.slice()).sort((a, b) => a[1] - b[1]);
  t.rows = (data.rows || []).map((r) => ({ left: r.left ?? '', right: r.right ?? '' }));
  t.errors = data.errors || [];
  t.notes = data.notes || [];
  t.selected = -1;
  t.addMode = false;
  // 校验失败时自动展开画布方便拖框，校验通过则默认折叠保持清爽
  t.canvasOpen = t.errors.length > 0;
  syncRowsToBoxes(t);
  renderTaskResult(t);
  await doRecalcTask(t);
}

function renderTaskResult(t) {
  const wrap = t.el.querySelector('[data-result]');
  if (!t.recognized) {
    wrap.hidden = true;
    return;
  }
  wrap.hidden = false;
  t.el.querySelector('[data-act="re-ai"]').hidden = !state.aiAvailable || !t.token;
  updateTaskMethodTag(t);

  const msgs = [];
  t.errors.forEach((e) => msgs.push(`<div class="msg err">${esc(e)}</div>`));
  if (t.errors.length) {
    msgs.push('<div class="msg warn">识别未完全通过校验：请手动调整 icon 框或补充 L / R 后继续生成。</div>');
  }
  t.notes.filter((n) => !/读数来源/.test(n)).forEach((n) => msgs.push(`<div class="msg info">${esc(n)}</div>`));
  t.el.querySelector('[data-msgs]').innerHTML = msgs.join('');

  syncCanvasPanel(t);
  renderTaskThumbs(t);
  renderTaskRows(t);
}

function syncCanvasPanel(t) {
  const panel = t.el.querySelector('[data-canvas-panel]');
  const btn = t.el.querySelector('[data-act="toggle-canvas"]');
  panel.hidden = !t.canvasOpen;
  btn.textContent = t.canvasOpen ? '收起画布' : '调整 icon 框';
  btn.classList.toggle('active', t.canvasOpen);
  if (t.canvasOpen && t.img) {
    layoutTaskCanvas(t);
    drawTaskCanvas(t);
  }
  const n = t.boxes.length;
  t.el.querySelector('[data-box-summary]').textContent =
    n === 3 ? '3 个框：双测试 icon' : n === 2 ? '2 个框：单测试 icon' : `当前 ${n} 个框（需要 2 或 3 个）`;
}

/* ---------------- 画布交互（每条任务独立） ---------------- */
function layoutTaskCanvas(t) {
  if (!t.img) return;
  const canvas = t.el.querySelector('[data-canvas]');
  const ctx = canvas.getContext('2d');
  const wrapW = canvas.parentElement.clientWidth || 760;
  t.scale = Math.min(1, wrapW / t.img.naturalWidth);
  const dpr = window.devicePixelRatio || 1;
  canvas.style.width = `${t.img.naturalWidth * t.scale}px`;
  canvas.style.height = `${t.img.naturalHeight * t.scale}px`;
  canvas.width = Math.round(t.img.naturalWidth * t.scale * dpr);
  canvas.height = Math.round(t.img.naturalHeight * t.scale * dpr);
  ctx.setTransform(dpr * t.scale, 0, 0, dpr * t.scale, 0, 0);
}

function drawTaskCanvas(t) {
  if (!t.img || !t.canvasOpen) return;
  const canvas = t.el.querySelector('[data-canvas]');
  const ctx = canvas.getContext('2d');
  const scale = t.scale || 1;
  ctx.clearRect(0, 0, t.img.naturalWidth, t.img.naturalHeight);
  ctx.drawImage(t.img, 0, 0);
  const lw = 2 / scale;
  t.boxes.forEach((b, i) => {
    const sel = i === t.selected;
    ctx.lineWidth = sel ? lw * 1.5 : lw;
    ctx.strokeStyle = sel ? '#ea580c' : '#2563eb';
    ctx.strokeRect(b[0], b[1], b[2], b[3]);
    ctx.fillStyle = sel ? '#ea580c' : '#2563eb';
    const fs = 13 / scale;
    ctx.font = `${fs}px sans-serif`;
    const label = ROLE_NAMES[i] || `多余框 ${i + 1}`;
    const tw = ctx.measureText(label).width + 8 / scale;
    ctx.fillRect(b[0], b[1] - fs - 6 / scale, tw, fs + 6 / scale);
    ctx.fillStyle = '#fff';
    ctx.fillText(label, b[0] + 4 / scale, b[1] - 5 / scale);
    const h = 10 / scale;
    ctx.fillStyle = sel ? '#ea580c' : '#2563eb';
    ctx.fillRect(b[0] + b[2] - h / 2, b[1] + b[3] - h / 2, h, h);
  });
  const n = t.boxes.length;
  t.el.querySelector('[data-box-summary]').textContent =
    n === 3 ? '3 个框：双测试 icon' : n === 2 ? '2 个框：单测试 icon' : `当前 ${n} 个框（需要 2 或 3 个）`;
  t.el.querySelector('[data-act="del-box"]').disabled = t.selected < 0;
  const addBtn = t.el.querySelector('[data-act="add-box"]');
  addBtn.classList.toggle('active', t.addMode);
  addBtn.disabled = n >= 3 && !t.addMode;
}

function bindTaskCanvas(t, canvas) {
  let drag = null;
  const toImg = (e) => {
    const r = canvas.getBoundingClientRect();
    return [(e.clientX - r.left) / (t.scale || 1), (e.clientY - r.top) / (t.scale || 1)];
  };
  canvas.addEventListener('pointerdown', (e) => {
    if (!t.img) return;
    const [x, y] = toImg(e);
    const tol = 12 / (t.scale || 1);
    canvas.setPointerCapture(e.pointerId);
    if (t.addMode) {
      drag = { type: 'new', x0: x, y0: y };
      t.boxes.push([x, y, 1, 1]);
      t.selected = t.boxes.length - 1;
      return;
    }
    for (let i = t.boxes.length - 1; i >= 0; i--) {
      const b = t.boxes[i];
      if (Math.abs(x - (b[0] + b[2])) < tol && Math.abs(y - (b[1] + b[3])) < tol) {
        drag = { type: 'resize', i, x0: x, y0: y, b: b.slice() };
        t.selected = i;
        drawTaskCanvas(t);
        return;
      }
    }
    for (let i = t.boxes.length - 1; i >= 0; i--) {
      const b = t.boxes[i];
      if (x >= b[0] && x <= b[0] + b[2] && y >= b[1] && y <= b[1] + b[3]) {
        drag = { type: 'move', i, x0: x, y0: y, b: b.slice() };
        t.selected = i;
        drawTaskCanvas(t);
        return;
      }
    }
    t.selected = -1;
    drawTaskCanvas(t);
  });

  canvas.addEventListener('pointermove', (e) => {
    if (!drag || !t.img) return;
    const [x, y] = toImg(e);
    const W = t.img.naturalWidth, H = t.img.naturalHeight;
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    if (drag.type === 'new') {
      const b = t.boxes[t.selected];
      b[0] = clamp(Math.min(drag.x0, x), 0, W);
      b[1] = clamp(Math.min(drag.y0, y), 0, H);
      b[2] = Math.min(Math.abs(x - drag.x0), W - b[0]);
      b[3] = Math.min(Math.abs(y - drag.y0), H - b[1]);
    } else if (drag.type === 'move') {
      const b = t.boxes[drag.i];
      b[0] = clamp(drag.b[0] + x - drag.x0, 0, W - b[2]);
      b[1] = clamp(drag.b[1] + y - drag.y0, 0, H - b[3]);
    } else {
      const b = t.boxes[drag.i];
      b[2] = clamp(drag.b[2] + x - drag.x0, 4, W - b[0]);
      b[3] = clamp(drag.b[3] + y - drag.y0, 4, H - b[1]);
    }
    drawTaskCanvas(t);
  });

  canvas.addEventListener('pointerup', () => {
    if (!drag) return;
    if (drag.type === 'new') {
      const b = t.boxes[t.selected];
      if (b[2] < 6 || b[3] < 6) { t.boxes.splice(t.selected, 1); t.selected = -1; }
      t.addMode = false;
    }
    drag = null;
    t.boxes = t.boxes.map((b) => b.map((v) => Math.round(v)));
    const sel = t.boxes[t.selected];
    t.boxes.sort((a, b) => a[1] - b[1]);
    t.selected = sel ? t.boxes.indexOf(sel) : -1;
    t.edited = true;
    syncRowsToBoxes(t);
    drawTaskCanvas(t);
    renderTaskThumbs(t);
    renderTaskRows(t);
    updateTaskMethodTag(t);
    recalcTask(t);
  });
}

window.addEventListener('resize', () => {
  state.tasks.forEach((t) => {
    if (t.canvasOpen && t.img) { layoutTaskCanvas(t); drawTaskCanvas(t); }
  });
});

function renderTaskThumbs(t) {
  const wrap = t.el.querySelector('[data-thumbs]');
  wrap.innerHTML = '';
  if (!t.img) return;
  t.boxes.forEach((b, i) => {
    const fig = document.createElement('figure');
    const c = document.createElement('canvas');
    c.width = Math.max(1, b[2]); c.height = Math.max(1, b[3]);
    c.getContext('2d').drawImage(t.img, b[0], b[1], b[2], b[3], 0, 0, b[2], b[3]);
    fig.appendChild(c);
    const cap = document.createElement('figcaption');
    cap.textContent = `${ROLE_NAMES[i] || '多余框'}`;
    fig.appendChild(cap);
    wrap.appendChild(fig);
  });
}

function renderTaskRows(t) {
  const tb = t.el.querySelector('[data-rows]');
  tb.innerHTML = '';
  if (!t.rows.length) {
    tb.innerHTML = '<tr><td colspan="4" class="muted">没有测试 icon：请展开画布框出 2 或 3 个 icon</td></tr>';
    return;
  }
  t.rows.forEach((r, i) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>O${i + 1}</td>
      <td><input type="text" inputmode="decimal" data-i="${i}" data-k="left" value="${esc(r.left)}"></td>
      <td><input type="text" inputmode="decimal" data-i="${i}" data-k="right" value="${esc(r.right)}"></td>
      <td data-x="${i}">—</td>`;
    tb.appendChild(tr);
  });
  tb.querySelectorAll('input').forEach((inp) => inp.addEventListener('input', () => {
    t.rows[inp.dataset.i][inp.dataset.k] = inp.value.trim();
    t.edited = true;
    updateTaskMethodTag(t);
    recalcTask(t);
  }));
}

function recalcTask(t) {
  clearTimeout(t.calcTimer);
  t.calcTimer = setTimeout(() => doRecalcTask(t), 120);
}

async function doRecalcTask(t) {
  const ok = t.rows.length > 0 && t.rows.every((r) => NUM_RE.test(String(r.left).trim()) && NUM_RE.test(String(r.right).trim()));
  const seq = ++t.calcSeq;
  if (!ok) {
    t.calc = null;
    t.rows.forEach((_, i) => { const td = t.el.querySelector(`[data-x="${i}"]`); if (td) td.textContent = '—'; });
    t.el.querySelector('[data-conclusion]').textContent = '—';
    t.el.querySelector('[data-algo2]').textContent = '';
    refreshAllLabelsAndButtons();
    updateAlgo2Summary();
    return;
  }
  try {
    const rows = t.rows.map((r, i) => ({ variant: `O${i + 1}`, left: normNum(r.left), right: normNum(r.right) }));
    const c = await postJSON('/api/calc', { rows });
    if (seq !== t.calcSeq) return;
    t.calc = c;
    c.xs.forEach((x, i) => { const td = t.el.querySelector(`[data-x="${i}"]`); if (td) td.textContent = x; });
    t.el.querySelector('[data-conclusion]').textContent = c.conclusion;
    t.el.querySelector('[data-algo2]').textContent = c.algo2_text;
    refreshAllLabelsAndButtons();
    updateAlgo2Summary();
  } catch (e) {
    $('globalStatus').textContent = '计算失败：' + e.message;
  }
}

function updateAlgo2Summary() {
  const ready = state.tasks.filter((t) => t.calc && t.calc.algo2_text);
  const card = $('algo2SummaryCard');
  if (ready.length < 2) {
    card.hidden = true;
    return;
  }
  card.hidden = false;
  $('algo2Summary').textContent = ready
    .map((t, idx) => `${t.game.trim() || `游戏${idx + 1}`}\n${t.calc.algo2_text}`)
    .join('\n\n');
}

/* ---------------- 顶部与底部统一操作 ---------------- */
$('globalDate').addEventListener('change', (e) => {
  state.tasks.forEach((t) => {
    if (!t.dateCustom) {
      t.date = e.target.value;
      t.el.querySelector('[data-in="date"]').value = t.date;
    }
  });
});

$('btnAddTask').addEventListener('click', () => {
  const t = createTask();
  t.el.querySelector('[data-in="game"]').focus();
});

$('btnBatchImport').addEventListener('click', () => $('batchFiles').click());
$('batchFiles').addEventListener('change', (e) => {
  if (e.target.files.length) importFiles(e.target.files);
  e.target.value = '';
});

document.addEventListener('paste', (e) => {
  if ($('tab-main').hidden) return;
  const item = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith('image/'));
  if (!item) return;
  e.preventDefault();
  const target = state.tasks.find((t) => t.id === state.focusedId) || state.tasks[0] || createTask();
  assignFileToTask(target, item.getAsFile());
});

$('btnRecognizeAll').addEventListener('click', async () => {
  const list = state.tasks.filter((t) => t.file);
  if (!list.length) return;
  state.busy = true;
  $('genResultCard').hidden = true;
  refreshAllLabelsAndButtons();
  for (let i = 0; i < list.length; i++) {
    $('globalStatus').textContent = list.length > 1
      ? `正在识别第 ${i + 1} / ${list.length} 张截图…`
      : '正在识别截图…';
    await recognizeSingleTask(list[i]);
  }
  state.busy = false;
  $('globalStatus').textContent = '';
  refreshAllLabelsAndButtons();
  updateAlgo2Summary();
});

$('btnGenerateAll').addEventListener('click', async () => {
  const active = state.tasks.filter((t) => t.file || t.game.trim());
  if (!active.length) return;

  for (let i = 0; i < active.length; i++) {
    const t = active[i];
    if (!t.game.trim()) {
      $('globalStatus').textContent = `请先填写第 #${state.tasks.indexOf(t) + 1} 条的游戏名`;
      t.el.querySelector('[data-in="game"]').focus();
      return;
    }
    if (!t.date) {
      $('globalStatus').textContent = `请先选择「${t.game.trim()}」的日期`;
      return;
    }
    if (!isTaskReadyToGenerate(t)) {
      $('globalStatus').textContent = `「${t.game.trim()}」尚未识别完成或数据不完整，请先识别并补全`;
      t.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
  }

  state.busy = true;
  $('globalStatus').textContent = active.length > 1 ? `正在生成 ${active.length} 份报告并打包…` : '正在生成 Word…';
  refreshAllLabelsAndButtons();
  try {
    const items = active.map((t) => ({
      token: t.token,
      game: t.game.trim(),
      date: t.date,
      boxes: t.boxes,
      rows: t.rows.map((r) => ({ left: normNum(r.left), right: normNum(r.right) })),
      method: t.edited ? '手动' : t.method,
    }));
    const res = await postJSON('/api/generate_batch', { items });
    renderGenerateResult(res);
    $('globalStatus').textContent = '';
    loadHistory();
  } catch (e) {
    $('globalStatus').textContent = '生成失败：' + e.message;
  } finally {
    state.busy = false;
    refreshAllLabelsAndButtons();
  }
});

function renderGenerateResult(res) {
  const card = $('genResultCard');
  card.hidden = false;
  if (!res.is_zip) {
    const it = res.items[0];
    card.innerHTML = `
      <div class="gen-result-head">
        <div>
          <div><b>已生成：${esc(res.filename)}</b></div>
          <div class="small" style="margin-top:4px;word-break:break-all">保存路径：${esc(it.path)}</div>
        </div>
        <a class="btn success" href="${res.download_url}">下载 Word</a>
      </div>
    `;
  } else {
    const lis = res.items.map((it) => `
      <li>
        <span>${esc(it.filename)} <span class="muted">（已保存至 output/）</span></span>
        <a href="${it.download_url}">单独下载 Word</a>
      </li>
    `).join('');
    card.innerHTML = `
      <div class="gen-result-head">
        <div>
          <div><b>已批量生成 ${res.count} 份 Word，并打包为：${esc(res.filename)}</b></div>
          <div class="small" style="margin-top:4px">各份 Word 均已保存到服务器 output/ 目录并记入历史记录。</div>
        </div>
        <a class="btn success" href="${res.download_url}">下载压缩包（ZIP）</a>
      </div>
      <ul class="gen-result-list">${lis}</ul>
    `;
  }
  card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

$('btnCopyAllAlgo2').addEventListener('click', (e) => {
  copyText($('algo2Summary').textContent, e.currentTarget, '一键复制全部');
});

$('btnClearDone').addEventListener('click', () => {
  state.tasks.forEach((t) => {
    if (t.previewUrl) URL.revokeObjectURL(t.previewUrl);
    if (t.el) t.el.remove();
  });
  state.tasks = [];
  $('genResultCard').hidden = true;
  $('algo2SummaryCard').hidden = true;
  $('globalStatus').textContent = '';
  createTask();
});

/* ---------------- 历史记录 ---------------- */
async function loadHistory() {
  try {
    const list = await api('/api/history');
    if (!list.length) { $('history').textContent = '暂无记录'; return; }
    const rows = list.map((r, i) => `<tr>
      <td>${esc(r['时间'])}</td><td>${esc(r['游戏名'])}</td><td>${esc(r['测试icon数'])}</td>
      <td>${esc(r['x1'])}${r['x2'] ? ' / ' + esc(r['x2']) : ''}</td>
      <td class="wrap">${esc(r['结论'])}</td><td>${esc(r['识别方式'])}</td>
      <td class="hist-ops">
        ${r.exists ? `<a href="/api/download?name=${encodeURIComponent(r['文件名'])}">下载</a>` : '<span class="muted">已删除</span>'}
        <button type="button" class="btn sm danger-ghost" data-del-hist="${i}">删除</button>
      </td></tr>`).join('');
    $('history').innerHTML = `<div class="history-scroll"><table><thead><tr><th>时间</th><th>游戏名</th><th>测试icon数</th><th>x1 / x2</th><th>结论</th><th>方式</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    $('history').querySelectorAll('[data-del-hist]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const item = list[Number(btn.dataset.delHist)];
        if (!item) return;
        const msg = item.exists
          ? `确定删除「${item['文件名']}」的导出记录及对应的 Word 文件吗？`
          : `确定移除「${item['文件名']}」的这条导出记录吗？`;
        if (!confirm(msg)) return;
        btn.disabled = true;
        try {
          await postJSON('/api/history/delete', { time: item['时间'], filename: item['文件名'], delete_file: true });
          await loadHistory();
        } catch (e) {
          alert('删除失败：' + e.message);
          btn.disabled = false;
        }
      });
    });
  } catch (e) { $('history').textContent = '读取失败：' + e.message; }
}

/* ---------------- 设置页 ---------------- */
function updateAINotice() {
  const mode = $('mode').value || (state.meta && state.meta.mode);
  $('aiNotice').hidden = !(mode === 'ai' || mode === 'local_then_ai');
}
$('mode').addEventListener('change', updateAINotice);

async function loadSettings() {
  try {
    const s = await api('/api/settings');
    $('setMode').value = s.mode;
    $('setIconW').value = s.icon_width_cm;
    $('setShotW').value = s.screenshot_width_cm;
    $('setMaxMb').value = s.max_upload_mb;
    $('setTimeout').value = s.ai_timeout_seconds;
    $('setOut').value = s.output_dir;
    renderProfiles(s);
  } catch (e) { $('setStatus').textContent = '读取失败：' + e.message; }
}

$('btnSaveSettings').addEventListener('click', async () => {
  try {
    await postJSON('/api/settings', {
      mode: $('setMode').value,
      icon_width_cm: parseFloat($('setIconW').value),
      screenshot_width_cm: parseFloat($('setShotW').value),
      max_upload_mb: parseFloat($('setMaxMb').value),
      ai_timeout_seconds: parseFloat($('setTimeout').value),
    });
    $('setStatus').textContent = '已保存';
    await loadMeta();
  } catch (e) { $('setStatus').textContent = '保存失败：' + e.message; }
});

function renderProfiles(s) {
  const wrap = $('profiles');
  if (!s.profiles.length) { wrap.innerHTML = '<p class="muted">还没有 AI 配置。</p>'; return; }
  wrap.innerHTML = '';
  s.profiles.forEach((p) => {
    const div = document.createElement('div');
    div.className = 'profile';
    div.innerHTML = `<label class="inline"><input type="radio" name="activeProf" ${p.id === s.active ? 'checked' : ''}> 当前使用</label>
      <span class="name">${esc(p.name)}</span>
      <span class="meta">${esc(p.base_url)} · ${esc(p.model)} · Key：${esc(p.key_mask || '未填写')}</span>
      <button type="button" class="btn sm" data-a="test">测试连接</button>
      <button type="button" class="btn sm" data-a="edit">编辑</button>
      <button type="button" class="btn sm danger-ghost" data-a="del">删除</button>
      <span class="muted small" data-r></span>`;
    div.querySelector('input').addEventListener('change', async () => {
      renderProfiles(await postJSON('/api/ai/active', { id: p.id }));
      await loadMeta();
    });
    div.querySelector('[data-a=edit]').addEventListener('click', () => {
      $('profId').value = p.id;
      $('profName').value = p.name;
      $('profUrl').value = p.base_url;
      $('profModel').value = p.model;
      $('profKey').value = '';
      $('profKey').placeholder = p.key_mask ? `已保存 ${p.key_mask}，留空表示不修改` : '请填写 API Key';
      $('profFormTitle').textContent = `编辑配置：${p.name}`;
    });
    div.querySelector('[data-a=del]').addEventListener('click', async () => {
      if (!confirm(`确定删除配置「${p.name}」？`)) return;
      renderProfiles(await api(`/api/ai/profile/${encodeURIComponent(p.id)}`, { method: 'DELETE' }));
      await loadMeta();
    });
    div.querySelector('[data-a=test]').addEventListener('click', async (e) => {
      const out = div.querySelector('[data-r]');
      e.target.disabled = true;
      out.textContent = '测试中（发送样例截图）…';
      try {
        const r = await postJSON('/api/ai/test', { id: p.id });
        out.textContent = r.match_sample ? `✅ 连接正常，样例识别正确（${r.seconds}s）`
          : r.ok ? `⚠️ 能返回结果，但与样例标准答案不完全一致：${JSON.stringify(r.rows)}`
            : `❌ ${(r.errors || []).join('；')}`;
      } catch (err) { out.textContent = '❌ ' + err.message; }
      finally { e.target.disabled = false; }
    });
    wrap.appendChild(div);
  });
}

function resetProfForm() {
  ['profId', 'profName', 'profUrl', 'profModel', 'profKey'].forEach((id) => { $(id).value = ''; });
  $('profKey').placeholder = '请填写 API Key';
  $('profFormTitle').textContent = '新增配置';
}
$('btnNewProf').addEventListener('click', resetProfForm);
$('btnSaveProf').addEventListener('click', async () => {
  try {
    const s = await postJSON('/api/ai/profile', {
      id: $('profId').value || null,
      name: $('profName').value.trim(),
      base_url: $('profUrl').value.trim(),
      model: $('profModel').value.trim(),
      api_key: $('profKey').value.trim() || null,
    });
    $('profStatus').textContent = '已保存';
    resetProfForm();
    renderProfiles(s);
    await loadMeta();
  } catch (e) { $('profStatus').textContent = '保存失败：' + e.message; }
});

/* ---------------- 初始化 ---------------- */
async function loadMeta() {
  const m = await api('/api/meta');
  state.meta = m;
  state.aiAvailable = m.ai_available;
  $('modeDefaultOpt').textContent = `按设置（${MODE_NAMES[m.mode]}）`;
  $('maxMb').textContent = m.max_upload_mb;
  $('logoutForm').hidden = !m.auth;
  updateAINotice();
  return m;
}

async function init() {
  $('globalDate').value = shanghaiToday();
  try {
    const m = await loadMeta();
    $('globalDate').value = m.today;
  } catch (e) {
    $('globalStatus').textContent = '初始化失败：' + e.message;
  }
  createTask();
  loadHistory();
}

init();
