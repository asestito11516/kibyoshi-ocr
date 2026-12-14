'use strict';

const $ = id => document.getElementById(id);
let catalog = [], draft = null, dirty = false, saveTask = null, saveTimer;
let editVersion = 0, loading = false, running = false, drawing = false;
let points = [], pending = null;
let additionNotice = '';
let draggedId = null, scrollFrame = null, pointerDrag = null, dragVisual = null;
let undoStack = [], redoStack = [], typingGroup = null, activeId = null;
let scanGesture = null;
let importingBook = false;
const ADD_BOOK = '__add_book__';

function error(message = '') { $('error').textContent = message; }
function status(message) { $('status').textContent = message; }
function path(kind) { return `/api/${kind}/${draft.book_id}/${draft.page_id}`; }

function historyState() {
  return JSON.stringify({ lines: draft.lines, regions: draft.regions, reviewed: draft.reviewed, activeId });
}

function updateHistoryButtons() {
  $('undo').disabled = loading || !!draggedId || !undoStack.length;
  $('redo').disabled = loading || !!draggedId || !redoStack.length;
}

function checkpoint() {
  undoStack.push(historyState());
  if (undoStack.length > 100) undoStack.shift();
  redoStack = [];
  typingGroup = null;
  updateHistoryButtons();
}

function recordTyping(id) {
  const now = Date.now();
  if (!typingGroup || typingGroup.id !== id || now - typingGroup.time > 1000) checkpoint();
  typingGroup = { id, time: now };
}

function restoreHistory(source, destination, label) {
  if (loading || draggedId || !source.length) return;
  destination.push(historyState());
  const state = JSON.parse(source.pop());
  draft.lines = state.lines;
  draft.regions = state.regions;
  typingGroup = null;
  changed(label);
  draft.reviewed = state.reviewed;
  renderLines();
  const index = draft.lines.findIndex(line => line.id === state.activeId);
  highlight(index >= 0 ? draft.lines[index] : {});
  if (index >= 0) {
    const row = $('lines').children[index];
    row.scrollIntoView({ block: 'nearest' });
    row.querySelector('textarea').focus({ preventScroll: true });
  }
  updateHistoryButtons();
}

$('undo').onclick = () => restoreHistory(undoStack, redoStack, 'Undone');
$('redo').onclick = () => restoreHistory(redoStack, undoStack, 'Redone');

async function api(url, body) {
  const response = await fetch(url, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || 'Request failed');
  return result;
}

function changed(notice = '') {
  additionNotice = notice;
  dirty = true;
  draft.reviewed = false;
  editVersion++;
  status(notice || 'Unsaved');
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => save().catch(e => error(e.message)), 700);
}

async function save() {
  clearTimeout(saveTimer);
  if (saveTask) {
    await saveTask;
    return dirty ? save() : undefined;
  }
  if (!dirty) return;
  const current = draft, version = editVersion;
  status('Saving…');
  saveTask = api(path('page'), JSON.parse(JSON.stringify(current)))
    .then(result => {
      current.revision = result.revision;
      if (version === editVersion) { dirty = false; status(additionNotice ? `${additionNotice} · Saved` : 'Saved'); }
    })
    .catch(e => { status('Not saved'); throw e; })
    .finally(() => { saveTask = null; });
  await saveTask;
  if (dirty) await save();
}

function clearSelection() {
  drawing = false;
  scanGesture = null;
  points = [];
  $('selection').setAttribute('points', '');
  $('run').disabled = true;
}

function showSelection() {
  $('selection').setAttribute('points', points.map(p => p.join(',')).join(' '));
}

function scale() {
  if (!draft) return;
  const fit = Math.max(0.03, ($('viewport').clientWidth - 20) / draft.width);
  const zoom = fit * Number($('zoom').value);
  $('scan').style.width = `${draft.width * zoom}px`;
  $('scan').style.height = `${draft.height * zoom}px`;
}

function highlight(line) {
  activeId = line.id || null;
  const box = line.bbox || [0, 0, 0, 0];
  ['x', 'y', 'width', 'height'].forEach((key, i) => $('activeLine').setAttribute(key, box[i]));
  for (const row of $('lines').children) row.classList.toggle('selected', row.dataset.id === activeId);
}

function lineAt(x, y) {
  // Overlapping boxes select the smallest enclosing line, rather than a larger block.
  return draft.lines.filter(line => {
    if (!line.bbox) return false;
    const [left, top, width, height] = line.bbox;
    return x >= left && x <= left + width && y >= top && y <= top + height;
  }).sort((a, b) => a.bbox[2] * a.bbox[3] - b.bbox[2] * b.bbox[3])[0];
}

function selectImageLine(position) {
  const line = lineAt(...position);
  if (!line) return;
  const row = Array.from($('lines').children).find(item => item.dataset.id === line.id);
  if (!row) return;
  highlight(line);
  row.scrollIntoView({ block: 'nearest' });
  const input = row.querySelector('textarea');
  input.focus({ preventScroll: true });
  input.select();
}

function moveLine(id, to) {
  const from = draft.lines.findIndex(line => line.id === id);
  if (from < 0 || !Number.isInteger(to) || to < 0 || to >= draft.lines.length || from === to) return;
  checkpoint();
  const [line] = draft.lines.splice(from, 1);
  draft.lines.splice(to, 0, line);
  changed(`Line ${from + 1} moved to ${to + 1}`);
  renderLines();
  highlight(line);
  const row = $('lines').children[to];
  row.scrollIntoView({ block: 'nearest' });
  row.querySelector('.number').focus({ preventScroll: true });
}

function editPosition(number, id) {
  if (number.querySelector('input')) return;
  const current = draft.lines.findIndex(line => line.id === id) + 1;
  const position = document.createElement('input');
  position.type = 'number';
  position.min = 1;
  position.max = draft.lines.length;
  position.step = 1;
  position.value = current;
  position.setAttribute('aria-label', `New position for line ${current}`);
  number.replaceChildren(position);
  let finished = false;
  const finish = apply => {
    if (finished) return;
    const value = Number(position.value);
    const valid = position.value !== '' && Number.isInteger(value) && value >= 1 && value <= draft.lines.length;
    if (apply && !valid) {
      position.setCustomValidity(`Enter a line number from 1 to ${draft.lines.length}.`);
      position.reportValidity();
      return;
    }
    finished = true;
    number.textContent = current;
    if (apply) moveLine(id, value - 1);
  };
  position.oninput = () => position.setCustomValidity('');
  position.onkeydown = event => {
    event.stopPropagation();
    if (event.key === 'Enter') { event.preventDefault(); finish(true); }
    if (event.key === 'Escape') { event.preventDefault(); finish(false); number.focus(); }
  };
  position.onblur = () => {
    // Commit valid positions; leaving an invalid field cancels the move.
    finish(position.value !== '' && position.checkValidity());
  };
  position.focus();
  position.select();
}

function startDragging(row) {
  const pane = $('lines'), box = row.getBoundingClientRect();
  const from = draft.lines.findIndex(line => line.id === pointerDrag.id);
  const slotHeight = box.height + parseFloat(getComputedStyle(row).marginBottom);
  const items = Array.from(pane.children).filter(item => item !== row).map(item => {
    const originalTop = item.offsetTop;
    return { row: item, originalTop, top: originalTop - (originalTop > row.offsetTop ? slotHeight : 0), height: item.getBoundingClientRect().height, margin: parseFloat(getComputedStyle(item).marginBottom) };
  });
  const preview = row.cloneNode(true);
  preview.classList.add('drag-preview');
  preview.setAttribute('aria-hidden', 'true');
  preview.style.width = `${box.width}px`;
  preview.querySelectorAll('textarea').forEach((input, i) => { input.value = row.querySelectorAll('textarea')[i].value; });
  const gap = document.createElement('div');
  gap.className = 'line-placeholder';
  gap.style.height = `${box.height}px`;
  gap.style.width = `${box.width}px`;
  gap.setAttribute('aria-hidden', 'true');
  pane.append(gap);
  document.body.append(preview);
  dragVisual = { row, preview, gap, items, to: from, slotHeight, height: box.height, left: box.left, offsetY: pointerDrag.y - box.top, lastTime: 0 };
  draggedId = pointerDrag.id;
  row.classList.add('dragging');
  items.forEach(item => item.row.classList.add('shifting'));
  document.body.classList.add('reordering');
  updateHistoryButtons();
  showDropPosition();
  scrollFrame = requestAnimationFrame(scrollWhileDragging);
}

function showDropPosition() {
  if (!dragVisual || !pointerDrag) return;
  const view = dragVisual, pane = $('lines'), paneBox = pane.getBoundingClientRect();
  const top = pointerDrag.currentY - view.offsetY;
  const center = top + view.height / 2 - paneBox.top + pane.scrollTop;
  // Use stable layout coordinates and a small dead zone to avoid jitter at boundaries.
  while (view.to < view.items.length && center > view.items[view.to].top + view.slotHeight + view.items[view.to].height / 2 + 4) view.to++;
  while (view.to > 0 && center < view.items[view.to - 1].top + view.items[view.to - 1].height / 2 - 4) view.to--;
  view.items.forEach((item, index) => {
    const target = item.top + (index >= view.to ? view.slotHeight : 0);
    item.row.style.transform = `translateY(${target - item.originalTop}px)`;
  });
  const last = view.items.at(-1);
  const gapTop = view.to < view.items.length ? view.items[view.to].top : last ? last.top + last.height + last.margin : view.row.offsetTop;
  view.gap.style.top = `${gapTop}px`;
  view.gap.style.left = `${view.row.offsetLeft}px`;
  view.preview.style.transform = `translate3d(${view.left}px, ${top}px, 0)`;
}

function stopDragging() {
  if (dragVisual) {
    dragVisual.preview?.remove();
    dragVisual.gap.remove();
    dragVisual.row.classList.remove('dragging');
    dragVisual.items.forEach(item => {
      item.row.classList.remove('shifting');
      item.row.style.transform = '';
    });
  }
  dragVisual = null;
  pointerDrag = null;
  draggedId = null;
  cancelAnimationFrame(scrollFrame);
  scrollFrame = null;
  document.body.classList.remove('reordering');
  updateHistoryButtons();
}

function scrollWhileDragging(time) {
  if (!draggedId || !pointerDrag || !dragVisual) return;
  const pane = $('lines'), box = pane.getBoundingClientRect();
  const elapsed = dragVisual.lastTime ? Math.min(32, time - dragVisual.lastTime) : 16;
  dragVisual.lastTime = time;
  if (pointerDrag.currentX >= box.left && pointerDrag.currentX <= box.right) {
    const y = pointerDrag.currentY;
    const speed = y < box.top + 55 ? -Math.min(1, (box.top + 55 - y) / 55) : y > box.bottom - 55 ? Math.min(1, (y - box.bottom + 55) / 55) : 0;
    pane.scrollTop += speed * elapsed * 0.65;
  }
  showDropPosition();
  scrollFrame = requestAnimationFrame(scrollWhileDragging);
}

function dropLine() {
  const id = draggedId, to = dragVisual.to, preview = dragVisual.preview;
  const start = preview.style.transform;
  dragVisual.preview = null;
  stopDragging();
  moveLine(id, to);
  const index = draft.lines.findIndex(line => line.id === id), row = $('lines').children[index];
  const box = row.getBoundingClientRect();
  row.style.visibility = 'hidden';
  const duration = matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 140;
  const animation = preview.animate([{ transform: start }, { transform: `translate3d(${box.left}px, ${box.top}px, 0)` }], { duration, easing: 'ease-out', fill: 'forwards' });
  const cleanup = () => { preview.remove(); row.style.visibility = ''; };
  animation.finished.then(cleanup, cleanup);
}

function renderLines() {
  $('lineBoxes').replaceChildren();
  for (const line of draft.lines) {
    if (!line.bbox) continue;
    const rect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    ['x', 'y', 'width', 'height'].forEach((key, i) => rect.setAttribute(key, line.bbox[i]));
    rect.setAttribute('stroke-width', '1');
    rect.setAttribute('vector-effect', 'non-scaling-stroke');
    $('lineBoxes').append(rect);
  }
  $('lines').replaceChildren();
  draft.lines.forEach((line, index) => {
    const row = document.createElement('div');
    row.className = 'line';
    row.classList.toggle('selected', line.id === activeId);
    row.dataset.id = line.id;
    const number = document.createElement('span');
    number.className = 'number';
    number.textContent = index + 1;
    number.tabIndex = 0;
    number.title = 'Drag to reorder; double-click to enter a line number';
    number.setAttribute('role', 'button');
    number.setAttribute('aria-label', `Move line ${index + 1}`);
    number.ondblclick = () => editPosition(number, line.id);
    number.onkeydown = event => {
      if (event.target === number && (event.key === 'Enter' || event.key === ' ')) {
        event.preventDefault();
        editPosition(number, line.id);
      }
    };
    number.onpointerdown = event => {
      if (event.button !== 0 || event.target !== number) return;
      pointerDrag = { id: line.id, x: event.clientX, y: event.clientY, currentX: event.clientX, currentY: event.clientY };
      number.setPointerCapture(event.pointerId);
    };
    number.onpointermove = event => {
      if (!pointerDrag || pointerDrag.id !== line.id) return;
      if (!draggedId && Math.hypot(event.clientX - pointerDrag.x, event.clientY - pointerDrag.y) < 5) return;
      pointerDrag.currentX = event.clientX;
      pointerDrag.currentY = event.clientY;
      if (!draggedId) startDragging(row);
      showDropPosition();
    };
    number.onpointerup = event => {
      if (!pointerDrag || pointerDrag.id !== line.id) return;
      if (!draggedId) { stopDragging(); return; }
      event.preventDefault();
      const pane = $('lines').getBoundingClientRect();
      if (event.clientX < pane.left || event.clientX > pane.right || event.clientY < pane.top || event.clientY > pane.bottom) {
        stopDragging();
        return;
      }
      pointerDrag.currentX = event.clientX;
      pointerDrag.currentY = event.clientY;
      showDropPosition();
      dropLine();
    };
    number.onpointercancel = stopDragging;
    number.onlostpointercapture = stopDragging;
    const input = document.createElement('textarea');
    input.value = line.text;
    input.placeholder = 'Type transcription here';
    input.rows = 1;
    input.lang = 'ja';
    input.spellcheck = false;
    input.setAttribute('aria-label', `Line ${index + 1}`);
    input.onfocus = () => highlight(line);
    input.onblur = () => { typingGroup = null; };
    input.oninput = () => {
      recordTyping(line.id);
      line.text = input.value.replace(/[\r\n]+/g, ' ');
      line.reviewed = false;
      changed();
    };
    const actions = document.createElement('div');
    actions.className = 'line-actions';
    const remove = document.createElement('button');
    remove.textContent = '×';
    remove.className = 'remove';
    remove.setAttribute('aria-label', `Remove line ${index + 1}`);
    remove.onclick = () => { checkpoint(); draft.lines.splice(index, 1); changed(); renderLines(); };
    actions.append(remove);
    row.append(number, input, actions);

    if (line.characters?.some(c => c.confidence < 0.8)) {
      const machine = document.createElement('div');
      machine.className = 'machine';
      machine.lang = 'ja';
      machine.title = 'Original OCR. Yellow: model score below 0.80.';
      for (const c of line.characters) {
        const character = document.createElement(c.confidence < 0.8 ? 'mark' : 'span');
        character.textContent = c.char;
        machine.append(character);
      }
      row.append(machine);
    }
    $('lines').append(row);
  });
}

async function load(book, page) {
  if (loading || running || pending) throw Error('Finish or cancel the OCR result before changing pages.');
  loading = true;
  updateHistoryButtons();
  try {
    await save();
    const next = await api(`/api/page/${book}/${page}`);
    draft = next;
    undoStack = [];
    redoStack = [];
    typingGroup = null;
    additionNotice = '';
    dirty = false;
    $('book').value = book;
    $('page').replaceChildren();
    catalog.filter(p => p.book_id === book).forEach(p => {
      $('page').add(new Option(String(Number(p.page_id.split('_').pop())), p.page_id));
    });
    $('page').value = page;
    clearSelection();
    highlight({});
    $('scan').setAttribute('viewBox', `0 0 ${draft.width} ${draft.height}`);
    $('pageImage').setAttribute('width', draft.width);
    $('pageImage').setAttribute('height', draft.height);
    // Hide the previous page until the replacement image has loaded.
    $('scan').style.visibility = 'hidden';
    $('pageImage').onload = () => { $('scan').style.visibility = 'visible'; };
    $('pageImage').setAttribute('href', path('image'));
    $('zoom').value = 1;
    scale();
    $('viewport').scrollTo(0, 0);
    renderLines();
    error();
    status('Saved');
  } finally { loading = false; $('book').disabled = false; updateHistoryButtons(); }
}

function point(event) {
  const p = new DOMPoint(event.clientX, event.clientY).matrixTransform($('scan').getScreenCTM().inverse());
  return [Math.round(Math.max(0, Math.min(draft.width, p.x))), Math.round(Math.max(0, Math.min(draft.height, p.y)))];
}

$('scan').onpointerdown = event => {
  if (!draft || running || loading || event.button !== 0) return;
  event.preventDefault();
  drawing = true;
  scanGesture = { x: event.clientX, y: event.clientY, start: point(event), moved: false };
  $('scan').setPointerCapture(event.pointerId);
};
$('scan').onpointermove = event => {
  if (!drawing || !scanGesture) return;
  if (!scanGesture.moved) {
    if (Math.hypot(event.clientX - scanGesture.x, event.clientY - scanGesture.y) < 5) return;
    scanGesture.moved = true;
    points = [scanGesture.start];
    $('run').disabled = true;
  }
  const p = point(event), last = points.at(-1);
  if (Math.hypot(p[0] - last[0], p[1] - last[1]) > 2 && points.length < 4998) {
    points.push(p);
    showSelection();
  }
};
$('scan').onpointerup = event => {
  if (!drawing || !scanGesture) return;
  const moved = scanGesture.moved;
  drawing = false;
  scanGesture = null;
  if (!moved) { selectImageLine(point(event)); return; }
  points.push(point(event), points[0]);
  showSelection();
  $('run').disabled = points.length < 4;
};
$('scan').onpointercancel = clearSelection;
$('clear').onclick = clearSelection;
$('zoom').oninput = scale;

$('run').onclick = async () => {
  if (running || points.length < 4) return;
  running = true;
  $('run').disabled = true;
  status('Running OCR…');
  error();
  const polygon = points.map(p => [...p]);
  try {
    const { job } = await api(path('ocr'), { polygon, mode: 'block' });
    let result;
    do {
      await new Promise(resolve => setTimeout(resolve, 700));
      result = await api(`/api/jobs/${job}`);
    } while (result.status !== 'complete');
    if (!result.result.lines.length) {
      status('No text detected in selection');
      return;
    }
    pending = { ...result.result, polygon };
    $('resultText').textContent = pending.lines.map(l => l.text).join('\n');
    $('result').hidden = false;
    status('');
  } catch (e) { error(e.message); status('OCR failed'); }
  finally { running = false; $('run').disabled = points.length < 4; }
};

$('addResult').onclick = () => {
  if (!pending) return;
  checkpoint();
  const region = { id: crypto.randomUUID(), polygon: pending.polygon, mode: 'block', provenance: pending.provenance };
  draft.regions.push(region);
  draft.lines.push(...pending.lines.map(l => ({ ...l, id: crypto.randomUUID(), region_id: region.id })));
  pending = null;
  $('result').hidden = true;
  clearSelection();
  changed();
  renderLines();
  $('lines').lastElementChild?.scrollIntoView({ block: 'nearest' });
};
$('cancelResult').onclick = () => { pending = null; $('result').hidden = true; status(dirty ? 'Unsaved' : 'Saved'); };
$('addLine').onclick = () => {
  if (!draft || loading) return;
  checkpoint();
  draft.lines.push({ id: crypto.randomUUID(), text: '', machine_text: '', characters: [], bbox: null, reviewed: false, region_id: null });
  changed(`Blank line ${draft.lines.length} added`);
  renderLines();
  const row = $('lines').lastElementChild;
  row.scrollIntoView({ block: 'nearest' });
  row.querySelector('textarea').focus({ preventScroll: true });
};
$('save').onclick = () => save().catch(e => error(e.message));
$('download').onclick = async () => {
  if (!draft || loading || $('download').disabled) return;
  const filename = `${draft.book_id}_${draft.page_id}.txt`;
  const text = draft.lines.map(line => line.text).join('\n');
  $('download').disabled = true;
  error();
  try {
    if (typeof window.showSaveFilePicker === 'function') {
      let handle;
      try {
        handle = await window.showSaveFilePicker({
          suggestedName: filename,
          types: [{ description: 'Transcription text', accept: { 'text/plain': ['.txt'] } }],
          excludeAcceptAllOption: true
        });
      } catch (e) {
        if (e.name === 'AbortError') return;
        if (!['SecurityError', 'NotAllowedError', 'NotSupportedError'].includes(e.name)) throw e;
        // Embedded or unsupported browsers use the local app's native dialog.
      }
      if (handle) {
        const writable = await handle.createWritable();
        try {
          await writable.write(text);
          await writable.close();
        } catch (e) {
          await writable.abort().catch(() => {});
          throw e;
        }
        status(`Saved ${handle.name}`);
        return;
      }
    }
    const result = await api('/api/save-text', { filename, text });
    if (!result.cancelled) status(`Saved ${result.filename}`);
  } catch (e) {
    error(e.message === 'Not found' ? 'Restart the editor server to enable TXT saving, then try again.' : e.message);
  } finally { $('download').disabled = false; }
};

async function changePage(book, page) {
  try { await load(book, page); }
  catch (e) { error(e.message); $('book').value = draft.book_id; $('page').value = draft.page_id; }
}

function fillBooks() {
  const current = draft?.book_id;
  $('book').replaceChildren();
  for (const book of [...new Set(catalog.map(page => page.book_id))]) {
    $('book').add(new Option(catalog.find(page => page.book_id === book).title, book));
  }
  $('book').add(new Option('Add new book…', ADD_BOOK));
  if (current) $('book').value = current;
}

function showAddBook() {
  if (!draft || loading) return;
  $('book').value = draft.book_id;
  if (importingBook) { error('A book is already loading.'); return; }
  if (loading || running || pending) { error('Finish or cancel the current OCR result before adding a book.'); return; }
  $('newBookId').value = '';
  $('addBookDialog').showModal();
}

async function addBook(entered) {
  const bookId = entered.trim();
  if (!/^[1-9][0-9]{0,19}$/.test(bookId)) { error('Enter the numeric NDL book ID, for example 2555035.'); return; }
  try {
    await save();
    importingBook = true;
    error();
    status('Loading book…');
    const { job } = await api('/api/books', { book_id: bookId });
    let state;
    while (true) {
      state = await api(`/api/books/jobs/${job}`);
      if (state.status !== 'running') break;
      status(state.message);
      await new Promise(resolve => setTimeout(resolve, 700));
    }
    if (state.status === 'failed') throw Error(state.error);
    catalog = await api('/api/pages');
    fillBooks();
    if (!loading && !running && !pending) await load(state.result.book_id, state.result.page_id);
    status(`Book loaded · ${state.result.page_count} pages`);
    if (state.result.ocr_failed.length) {
      error(`Book loaded, but OCR failed on ${state.result.ocr_failed.length} page(s). Those images are available for lasso OCR.`);
    }
  } catch (e) {
    error(e.message === 'Not found' ? 'Restart the editor server to enable book imports, then try again.' : e.message);
    status('Book not loaded');
  } finally { importingBook = false; }
}

$('bookForm').onsubmit = event => {
  event.preventDefault();
  const entered = $('newBookId').value;
  $('addBookDialog').close();
  addBook(entered);
};
$('cancelBook').onclick = () => $('addBookDialog').close();
$('book').onchange = () => {
  const book = $('book').value;
  if (book === ADD_BOOK) showAddBook();
  else changePage(book, catalog.find(page => page.book_id === book).page_id);
};
$('page').onchange = () => changePage($('book').value, $('page').value);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') { clearSelection(); stopDragging(); }
  if ((event.ctrlKey || event.metaKey) && event.key === 's') { event.preventDefault(); save().catch(e => error(e.message)); }
  if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.isComposing) {
    const key = event.key.toLowerCase();
    // Position inputs keep their native text-editing shortcuts.
    if (event.target.matches('.number input')) return;
    if (key === 'z' || key === 'y') {
      event.preventDefault();
      if (key === 'y' || event.shiftKey) restoreHistory(redoStack, undoStack, 'Redone');
      else restoreHistory(undoStack, redoStack, 'Undone');
    }
  }
});
window.addEventListener('resize', scale);
window.addEventListener('beforeunload', event => {
  if (dirty || running || pending || importingBook) { event.preventDefault(); event.returnValue = ''; }
});

(async () => {
  catalog = await api('/api/pages');
  fillBooks();
  await load(catalog[0].book_id, catalog[0].page_id);
})().catch(e => error(e.message));
