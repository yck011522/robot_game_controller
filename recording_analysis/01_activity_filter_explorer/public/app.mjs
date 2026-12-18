/** Browser-only explorer: Layer 1 signals, linked timelines, fixed SG and independent threshold shading. */
import { clampRange, contextTracks, flagRanges, thresholdDuration, thresholdFlags } from './signal.mjs';

const COLOURS = ['#0072B2', '#D99000', '#009E73', '#D55E00', '#B26DA5', '#4CA6C5']; // Joint 1..6 colours remain identical in every view.
const SPECS = [
  { id: 'dial-position', title: 'Dial position', subtitle: 'Mapped dial position in robot degrees', unit: '°', source: 'dialPosition' },
  { id: 'dial-speed', title: 'Dial speed', subtitle: 'Absolute mean SG dial velocity; physical dial degrees/s', unit: '°/s', source: 'dialSpeed', threshold: 2, sliderMax: 20 },
  { id: 'lead', title: 'Absolute dial lead', subtitle: '|mapped dial position − robot position| · robot degrees', unit: '°', source: 'leadAbs', threshold: 1, sliderMax: 10, step: .01, yMax: 10 },
  { id: 'robot-position', title: 'Robot joint position', subtitle: 'Signed measured robot position', unit: '°', source: 'robotPosition' },
  { id: 'robot-speed', title: 'Robot joint speed', subtitle: 'Absolute mean SG robot velocity; robot degrees/s', unit: '°/s', source: 'robotSpeed', threshold: .2, sliderMax: 5, step: .01 },
]; // These thresholds are starting visual references, not enabled exclusion rules.
const state = { index: null, data: null, key: null, windowMs: 500, sequence: 0, ready: false,
  range: [1, 300], bounds: [0, 300], mode: 'settled', visible: [true, true, true, true, true, true], cursor: null, brush: null,
  dialSpeed: null, robotSpeed: null, loading: false }; // Shared UI state; only the current page session is affected.
const charts = []; // Five vertically stacked chart controllers.
let redrawPending = false; // Merge resize/pan redraws into one animation frame.
let rangeTimer = null; // Debounce range fetches while panning outside the loaded view.
let libraryLimit = 60; // Bound DOM work when browsing thousands of available sides.
let previousQuery = ""; // Reset pagination after changing a search.
const $ = id => document.getElementById(id); // Element lookup helper for fixed local markup.

/** Format a number without turning missing data into a false zero. */
function number(value, digits = 2) { return value === null || !Number.isFinite(value) ? '—' : value.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: 0 }); }
/** Escape Layer 1 metadata before inserting the few HTML templates used for library cards. */
function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char])); }
/** Update the single visible load/compute status without changing selected rules or data. */
function status(message, busy = false) { $('status').textContent = message; $('status').classList.toggle('busy', busy); }
/** Surface a loading or computation failure and retain the previous library selection for retry. */
function showError(error) { $('error').textContent = error.message || String(error); $('error').hidden = false; status('Needs attention'); document.body.classList.remove('loading'); state.loading = false; }

/** Search the full corpus but render only a bounded page plus the matched pinned examples. */
function renderLibrary() {
  const query = $('search').value.trim().toLowerCase(); // Metadata-only search never loads recording signals.
  if (query !== previousQuery) { libraryLimit = 60; previousQuery = query; }
  const container = $('library'); container.replaceChildren();
  let remaining = 0;
  for (const group of ['low', 'high', 'custom']) {
    const matches = state.index.sides.filter(side => side.group === group && `${side.key} ${side.game} ${side.side} ${side.profile} ${side.label}`.toLowerCase().includes(query));
    const entries = group === 'custom' ? matches.slice(0, libraryLimit) : matches;
    remaining += matches.length - entries.length;
    if (!entries.length) continue;
    const heading = document.createElement('div'); heading.className = 'library-group';
    heading.innerHTML = `${group === 'low' ? 'Quiet examples' : group === 'high' ? 'Active examples' : 'All other side-games'}<span>${matches.length.toLocaleString()}</span>`;
    container.append(heading);
    for (const side of entries) {
      const button = document.createElement('button'); button.className = `side-card${side.key === state.key ? ' selected' : ''}`;
      button.dataset.key = side.key; button.setAttribute('aria-pressed', String(side.key === state.key));
      button.innerHTML = `<span class="card-title">${escapeHtml(side.label)}<span class="side-tag">SIDE ${side.side.toUpperCase()}</span></span><span class="card-time">${escapeHtml(side.game.replace('_', ' / '))}</span><span class="card-bottom"><span>${number(side.travelRad, 2)} rad travel</span><strong>${escapeHtml(side.profile)}</strong></span>`;
      button.title = 'Layer 1 side-game. Pinned groups are historical examples, not activity classifications.';
      button.addEventListener('click', () => loadSide(side.key)); container.append(button);
    }
  }
  if (remaining) { const more = document.createElement('button'); more.className = 'quiet-button'; more.textContent = `Show 60 more (${remaining.toLocaleString()} remaining)`; more.onclick = () => { libraryLimit += 60; renderLibrary(); }; container.append(more); }
  if (!container.children.length) { const empty = document.createElement('p'); empty.textContent = 'No side-games match this search.'; container.append(empty); }
}

/** Build the five context metrics and the selected-side heading from its Layer 1 metadata. */
function renderMetadata() {
  const meta = state.data.meta; // Fixed recording context, not a live classifier result.
  $('side-group').textContent = `${meta.group === 'high' ? 'HIGHLY ACTIVE EXAMPLE' : meta.group === 'low' ? 'LOW-ACTIVITY EXAMPLE' : 'LAYER 1 SIDE-GAME'} · ${meta.label}`;
  $('side-title').textContent = `${meta.game.replace('_', ' · ')}  /  Side ${meta.side.toUpperCase()}`;
  $('side-subtitle').textContent = `${meta.profile} · all six axes · Layer 1 intermediate data`;
  const values = [['Total travel', meta.travelRad, 'rad', 3], ['Active play', meta.activePlayS, 's', 2], ['Configured play', meta.configuredPlayS, 's', 0], ['Paused play', meta.pausedPlayS, 's', 2], ['Final ledger score', meta.score, '', 0]]; // Whole-recording travel versus shared play timing, kept explicit.
  $('metrics').innerHTML = values.map(([label, value, unit, digits]) => `<div class="metric"><div class="metric-label">${label}</div><div class="metric-value">${number(value, digits)}<small>${unit}</small></div></div>`).join('');
}

/** Set a linked wall-time range, clamp it to recording data, and redraw all five panels together. */
function setRange(range, mode = 'custom') {
  if (!state.data || !range.every(Number.isFinite) || range[1] <= range[0]) return;
  ++state.sequence; clearTimeout(rangeTimer); // Immediately invalidate every older side/range response.
  const bounded = clampRange(range, state.bounds); // Full recording bounds, independent of the loaded trace slice.
  const capped = bounded[1] - bounded[0] > state.data.maxViewS;
  state.range = capped ? [bounded[0], bounded[0] + state.data.maxViewS] : bounded;
  state.mode = mode; state.brush = null;
  $('time-start').value = state.range[0].toFixed(2); $('time-end').value = state.range[1].toFixed(2);
  document.querySelectorAll('[data-view]').forEach(button => button.classList.toggle('active', button.dataset.view === mode));
  $('range-notice').textContent = capped ? 'This recording is long: showing the first 30 minutes of the requested range. Use the navigator or time fields to inspect another interval.' : 'Detailed views use every stored 20 Hz bin, up to 30 minutes at a time.';
  renderPhases(); renderNavigator();
  const loaded = [state.data.start, state.data.start + state.data.count * state.data.dt];
  if (state.range[0] < loaded[0] - 1e-7 || state.range[1] > loaded[1] + 1e-7) {
    clearTimeout(rangeTimer); state.ready = false;
    for (const chart of charts) chart.setSeries(null);
    status('Loading selected time range...', true);
    rangeTimer = setTimeout(() => loadRange([...state.range]), 160);
  } else if (!state.ready) {
    for (const chart of charts) chart.setSeries(chart.spec.source === 'leadAbs' ? state.data.leadAbs : state.data.signals[chart.spec.source]);
    state.ready = true; state.loading = false; status('Layer 1 / ready');
  }
  renderAll();
}

/** Choose an explicit time preset; the initial one merely leaves the known play-entry reseat outside the view. */
function presetRange(mode) {
  const play = state.data.phases.filter(phase => phase.stage === 'play'); // Includes paused play for the wall-time domain.
  const end = play.length ? Math.max(...play.map(phase => phase.end)) : state.bounds[1]; // Actual recorded play end.
  setRange(mode === 'recording' ? state.bounds : [mode === 'settled' && end > 1 ? 1 : 0, mode === 'settled' ? Math.min(end, 301) : end], mode);
}

/** Draw stage, side-specific practice and pause/run bars on exactly the same time domain as all five plots. */
function renderPhases() {
  if (!state.data) return;
  const tracks = contextTracks(state.data.phases, state.data.practice || []); // Uncovered controller time stays visibly unknown, never free play.
  const names = { free: 'Free play', running: 'Running', paused: 'Paused', tutorial: 'Tutorial', play: 'Play', reset: 'Reset', idle: 'Idle', conclusion: 'Conclusion', daydreaming: 'Daydreaming' }; // Human-readable source labels.
  for (const [name, element] of [['stage', 'phase-strip'], ['practice', 'practice-strip'], ['running', 'running-strip']]) {
    const strip = $(element); strip.replaceChildren(); // Each bar independently clips its known intervals to the shared zoom.
    strip.title = name === 'practice' ? 'Hatched gaps: no fresh controller practice observation. Practice player is not a count of people.' : 'Hatched gaps: no recorded state coverage.';
    for (const interval of tracks[name]) {
      const left = Math.max(state.range[0], interval.start); const right = Math.min(state.range[1], interval.end); // Visible wall-clock intersection.
      if (right <= left) continue;
      const block = document.createElement('div'); // One known source interval, not an activity-filter result.
      const player = /^p[1-6]$/.test(interval.value) ? Number(interval.value[1]) : null; // Practice Pn uses the same colour as joint n.
      const label = player ? `P${player}` : names[interval.value] || interval.value; // Short labels remain readable in narrow practice steps.
      block.className = `phase-block context-block ${player ? 'practice-player' : interval.value === 'paused' ? 'pause' : interval.value === 'running' ? 'running' : interval.value === 'free' ? 'free-play' : interval.value === 'tutorial' ? 'tutorial' : interval.value === 'play' ? '' : 'other'}`;
      block.dataset.value = interval.value;
      block.style.left = `${(left - state.range[0]) / (state.range[1] - state.range[0]) * 100}%`;
      block.style.width = `${(right - left) / (state.range[1] - state.range[0]) * 100}%`;
      if (player) { block.style.backgroundColor = COLOURS[player - 1] + '33'; block.style.boxShadow = `inset 0 2px ${COLOURS[player - 1]}`; }
      block.textContent = label;
      block.title = `${player ? `Practice player ${player}` : label}: ${number(interval.start, 3)}–${number(interval.end, 3)}s (${number(interval.end - interval.start, 3)}s)`;
      strip.append(block);
    }
    const cursor = document.createElement('i'); cursor.className = 'context-cursor'; cursor.hidden = true; strip.append(cursor); // Linked hover marker, independent of the interval colours.
  }
}

/** Render full-recording state context and an exact selected-window marker, even for multi-hour sides. */
function renderNavigator() {
  const full = state.bounds[1] - state.bounds[0]; // Navigator always spans the entire recording.
  const overview = $('recording-overview'); overview.replaceChildren();
  for (const phase of state.data.phases) {
    const block = document.createElement('span');
    block.style.cssText = `position:absolute;left:${100*(phase.start-state.bounds[0])/full}%;width:${100*(phase.end-phase.start)/full}%;height:100%;background:${phase.paused ? '#d9900066' : phase.stage === 'play' ? '#009e7355' : '#0072b244'}`;
    block.title = `${phase.stage}${phase.paused ? ' / paused' : ''}: ${number(phase.start,1)} to ${number(phase.end,1)} s`; overview.append(block);
  }
  const marker = document.createElement('span'); marker.className = 'overview-selection';
  marker.style.left = `${100*(state.range[0]-state.bounds[0])/full}%`; marker.style.width = `${100*(state.range[1]-state.range[0])/full}%`; overview.append(marker);
  const slider = $('recording-position'); slider.min = state.bounds[0]; slider.max = Math.max(state.bounds[0],state.bounds[1]-(state.range[1]-state.range[0])); slider.value = state.range[0];
  $('recording-span').textContent = `Full recording: ${number(full/60,1)} min. Showing ${number(state.range[0],1)} to ${number(state.range[1],1)} s.`;
}

/** Attach the selected Layer 1 payload without retaining another copy of its JSON arrays. */
function applyPayload(payload) {
  for (const [field, channels] of Object.entries(payload.signals)) payload.signals[field] = channels.map(channel => Float64Array.from(channel, value => value === null ? NaN : value));
  state.data = payload; state.windowMs = payload.windowMs; state.bounds = payload.bounds;
  state.data.leadAbs = payload.signals.lead; state.dialSpeed = payload.signals.dialSpeed; state.robotSpeed = payload.signals.robotSpeed;
  for (const chart of charts) chart.setSeries(chart.spec.source === 'leadAbs' ? state.data.leadAbs : payload.signals[chart.spec.source]);
  state.loading = false; state.ready = true; window.explorerReady = true; document.body.classList.remove('loading');
  $('speed-source').textContent = `${payload.windowMs} ms SG / ${Math.round(1/payload.dt)} Hz stored output`;
  status('Layer 1 / ready');
}

/** Fetch a validated API response; surface reader errors with their actionable message. */
async function fetchPayload(path) {
  const response = await fetch(path); const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || `Data load failed (${response.status})`);
  return payload;
}

/** Select any available side; only its initial bounded range is read, with no browser speed calculation. */
async function loadSide(key) {
  clearTimeout(rangeTimer);
  const generation = ++state.sequence; const begin = performance.now();
  state.key = key; state.data = null; state.loading = true; state.ready = false; state.cursor = null; $('error').hidden = true;
  renderLibrary(); status('Loading Layer 1 signals...', true); document.body.classList.add('loading');
  for (const chart of charts) chart.setSeries(null);
  try {
    const payload = await fetchPayload(`/api/side/${encodeURIComponent(key)}`);
    if (generation !== state.sequence) return;
    applyPayload(payload); renderMetadata(); setRange(payload.view, 'settled');
    state.lastLoadMs = performance.now() - begin; // Measurable fetch/parse/attach time; drawing follows on the next frame.
  } catch (error) { if (generation === state.sequence) showError(error); }
}

/** Fetch a newly selected detail interval; stale responses cannot overwrite a newer side or range. */
async function loadRange(range) {
  const generation = ++state.sequence; const key = state.key;
  state.loading = true;
  try {
    const payload = await fetchPayload(`/api/side/${encodeURIComponent(key)}?start=${range[0]}&end=${range[1]}`);
    if (generation !== state.sequence) return;
    applyPayload(payload); $('error').hidden = true; renderPhases(); renderNavigator(); renderAll();
  } catch (error) { if (generation === state.sequence) showError(error); }
}

/** Schedule one expensive base redraw; hover crosshairs use separate overlays and remain inexpensive. */
function renderAll() {
  if (redrawPending) return;
  redrawPending = true;
  requestAnimationFrame(() => { redrawPending = false; charts.forEach(chart => chart.renderBase()); drawOverlays(); });
}

/** Show the same probe instant and values on all five charts without rerendering their signal paths. */
function drawOverlays() {
  $('probe-clock').textContent = state.cursor === null ? 'Hover over a plot to inspect a moment' : `Probe: ${number(state.cursor, 3)} s since play entry`;
  document.querySelectorAll('.context-cursor').forEach(cursor => { // Show the exact same instant on the three context bars.
    cursor.hidden = state.cursor === null || state.cursor < state.range[0] || state.cursor > state.range[1];
    if (!cursor.hidden) cursor.style.left = `${(state.cursor - state.range[0]) / (state.range[1] - state.range[0]) * 100}%`;
  });
  charts.forEach(chart => { chart.renderOverlay(); chart.renderValues(); });
}

/** Select a readable tick spacing near the requested number of ticks. */
function tickStep(span, count = 5) {
  const target = span / count; // Desired rough interval.
  const power = 10 ** Math.floor(Math.log10(Math.max(target, 1e-12))); // Decimal scale of interval.
  return [1, 2, 5, 10].map(value => value * power).find(value => value >= target) || power * 10;
}

/** One stacked canvas plot, with independent threshold/Y control and shared time interactions. */
class Chart {
  /** Create the panel and attach local controls; all signal values remain full resolution. */
  constructor(spec, index) {
    this.spec = spec; this.series = null; this.threshold = spec.threshold ?? null; this.yMax = spec.yMax ?? null; this.flags = null; this.ranges = []; this.drag = null; // Per-chart display/threshold state.
    this.card = document.createElement('section'); this.card.className = 'chart-card'; this.card.id = `chart-${spec.id}`; // Stable chart identifiers for links and QA.
    this.card.innerHTML = `<header class="chart-header"><div class="chart-heading"><span class="chart-number">0${index + 1}</span><div><h3 class="chart-title">${spec.title}</h3><p class="chart-subtitle">${spec.subtitle}</p></div></div><div class="chart-controls">${this.threshold === null ? '' : `<label class="threshold-control">Threshold <input type="number" min="0" step="${spec.step ?? .1}" value="${this.threshold}" aria-label="${spec.title} threshold"><span>${spec.unit}</span><input type="range" min="0" max="${spec.sliderMax}" step="${spec.step ?? .1}" value="${this.threshold}" aria-label="${spec.title} threshold slider"></label><span class="threshold-badge">Waiting for data</span>`}<label class="y-control">Y max <input type="number" min="0.001" step="any" placeholder="Auto" value="${this.yMax ?? ''}" aria-label="${spec.title} maximum Y value"></label></div></header><div class="plot-wrap"><canvas class="plot-base" aria-label="${spec.title} traces"></canvas><canvas class="plot-overlay" aria-label="Drag to zoom ${spec.title}" tabindex="0"></canvas></div><div class="chart-values"></div><div class="chart-caption"></div>`;
    $('charts').append(this.card);
    this.wrapper = this.card.querySelector('.plot-wrap'); this.base = this.card.querySelector('.plot-base'); this.overlay = this.card.querySelector('.plot-overlay'); // Separate persistent signals from hover drawing.
    this.valueRow = this.card.querySelector('.chart-values'); this.caption = this.card.querySelector('.chart-caption'); // Numeric probe and display caveats.
    this.valueRow.innerHTML = COLOURS.map((colour, joint) => `<span class="value-chip"><i class="joint-dot" style="background:${colour}"></i>J${joint + 1} <b>—</b></span>`).join('');
    this.numberInput = this.card.querySelector('.threshold-control input[type=number]'); this.sliderInput = this.card.querySelector('.threshold-control input[type=range]'); // Optional threshold widgets only on plots 2/3/5.
    if (this.numberInput) {
      this.numberInput.addEventListener('input', () => { if (this.numberInput.value !== '') this.setThreshold(Number(this.numberInput.value)); });
      this.numberInput.addEventListener('blur', () => { if (this.numberInput.value === '') this.numberInput.value = this.threshold; });
      this.sliderInput.addEventListener('input', () => this.setThreshold(Number(this.sliderInput.value)));
    }
    this.card.querySelector('.y-control input').addEventListener('input', event => { // A display cap never changes the threshold classification.
      const value = event.target.value.trim(); this.yMax = value && Number(value) > 0 ? Number(value) : null; this.renderBase(); this.renderOverlay();
    });
    new ResizeObserver(() => { this.renderBase(); this.renderOverlay(); }).observe(this.wrapper); // Keep sharp canvas backing sizes at the current responsive layout.
    this.overlay.addEventListener('pointerdown', event => this.pointerDown(event));
    this.overlay.addEventListener('pointermove', event => this.pointerMove(event));
    this.overlay.addEventListener('pointerup', event => this.pointerUp(event));
    this.overlay.addEventListener('pointercancel', () => { this.drag = null; state.brush = null; drawOverlays(); });
    this.overlay.addEventListener('pointerleave', () => { if (!this.drag) { state.cursor = null; drawOverlays(); } });
    this.overlay.addEventListener('dblclick', () => presetRange('settled'));
    this.overlay.addEventListener('wheel', event => { // Normal wheel scrolling still scrolls the page.
      if (!event.ctrlKey || !state.data || !this.geometry) return;
      event.preventDefault(); const anchor = this.eventTime(event); const factor = Math.exp(event.deltaY * .002); // Zoom about the cursor, not an arbitrary chart centre.
      setRange([anchor - (anchor - state.range[0]) * factor, anchor + (state.range[1] - anchor) * factor]);
    }, { passive: false });
    this.overlay.addEventListener('keydown', event => { if (event.key === 'Escape') { presetRange('settled'); event.preventDefault(); } });
  }

  /** Attach a new complete six-axis source and rebuild its independent any-axis threshold states. */
  setSeries(series) {
    this.series = series; this.flags = null; this.ranges = [];
    if (this.threshold !== null && series) this.recomputeThreshold();
    if (!series && this.threshold !== null) { this.stats = null; this.card.querySelector('.threshold-badge').textContent = 'Loading data'; this.caption.textContent = ''; }
  }
  /** Update a visual threshold immediately; this never recalculates SG or discards observations. */
  setThreshold(value) {
    if (!Number.isFinite(value) || value < 0) return;
    this.threshold = value;
    if (value > Number(this.sliderInput.max)) this.sliderInput.max = String(Math.max(value, value * 1.2));
    this.numberInput.value = value; this.sliderInput.value = value;
    this.recomputeThreshold(); this.renderBase(); this.renderOverlay();
  }
  /** Compute above/below/unknown flags from all axes, retaining brief crossings and unknown gaps. */
  recomputeThreshold() { if (!this.series) return; this.flags = thresholdFlags(this.series, this.threshold); this.ranges = flagRanges(this.flags); }
  /** Allocate a crisp canvas for the current CSS dimensions, with a bounded pixel density. */
  context(canvas) {
    const rect = this.wrapper.getBoundingClientRect(); const ratio = Math.min(2, window.devicePixelRatio || 1); // Avoid excessive backing memory on very high-DPI displays.
    const width = Math.max(200, rect.width); const height = Math.max(100, rect.height); // Responsive logical pixels.
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) { canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio); }
    const ctx = canvas.getContext('2d'); ctx.setTransform(ratio, 0, 0, ratio, 0, 0); ctx.clearRect(0, 0, width, height);
    return { ctx, width, height };
  }
  /** Convert mouse/pointer X to the current linked time domain, clamped to the plot area. */
  eventTime(event) {
    const rect = this.overlay.getBoundingClientRect(); const g = this.geometry; // Current canvas coordinates and plot margins.
    const fraction = Math.min(1, Math.max(0, (event.clientX - rect.left - g.left) / g.plotWidth));
    return state.range[0] + fraction * (state.range[1] - state.range[0]);
  }
  /** Begin drag-to-zoom or Shift-drag-to-pan without changing the underlying sample selection. */
  pointerDown(event) {
    if (!this.geometry || !state.data || event.button !== 0) return;
    this.drag = { x: event.clientX, time: this.eventTime(event), range: [...state.range], pan: event.shiftKey }; // Snapshot original domain for stable panning.
    this.overlay.setPointerCapture(event.pointerId); state.cursor = this.drag.time; drawOverlays();
  }
  /** Preview a shared zoom brush, pan the domain, or move the linked hover crosshair. */
  pointerMove(event) {
    if (!this.geometry || !state.data) return;
    const time = this.eventTime(event); // Exact visible clock coordinate under the pointer.
    state.cursor = time;
    if (this.drag?.pan) {
      const delta = (event.clientX - this.drag.x) / this.geometry.plotWidth * (this.drag.range[1] - this.drag.range[0]); // Pan speed based on the original range.
      setRange([this.drag.range[0] - delta, this.drag.range[1] - delta]);
    } else if (this.drag) state.brush = [Math.min(this.drag.time, time), Math.max(this.drag.time, time)];
    drawOverlays();
  }
  /** Commit a zoom brush; very small drags remain a probe rather than collapsing the time axis. */
  pointerUp(event) {
    if (!this.drag) return;
    const drag = this.drag; this.drag = null; // End capture before applying a new geometry.
    if (!drag.pan && Math.abs(event.clientX - drag.x) >= 5) setRange([Math.min(drag.time, this.eventTime(event)), Math.max(drag.time, this.eventTime(event))]);
    state.brush = null;
    if (this.overlay.hasPointerCapture(event.pointerId)) this.overlay.releasePointerCapture(event.pointerId);
    drawOverlays();
  }

  /** Draw grid, all-resolution threshold intervals and peak-preserving signal envelopes on a persistent base canvas. */
  renderBase() {
    const { ctx, width, height } = this.context(this.base); // Logical canvas size, independent of display pixel density.
    const g = { left: 61, right: 17, top: 10, bottom: 29, plotWidth: width - 78, plotHeight: height - 39 }; // Fixed readable axis margins.
    this.geometry = g;
    if (!this.series || !state.data) { ctx.fillStyle = '#91a08b'; ctx.font = '12px Segoe UI'; ctx.fillText('Preparing local signals…', g.left, height / 2); return; }
    const data = state.data; const span = state.range[1] - state.range[0]; // Uniform-grid data and current shared domain.
    const first = Math.max(0, Math.floor((state.range[0] - data.start) / data.dt)); const last = Math.min(data.count - 1, Math.ceil((state.range[1] - data.start) / data.dt)); // Include edge points, canvas clip retains exact visible range.
    let low = Infinity; let high = -Infinity; // Full visible data amplitude, before any manual Y cap.
    for (let joint = 0; joint < 6; joint++) if (state.visible[joint]) {
      const channel = this.series[joint];
      for (let index = first; index <= last; index++) { const value = channel[index]; if (value !== null && Number.isFinite(value)) { low = Math.min(low, value); high = Math.max(high, value); } }
    }
    const positive = this.spec.source.includes('Speed') || this.spec.source === 'leadAbs'; // Speeds/absolute lead have meaningful nonnegative axes.
    if (!Number.isFinite(low)) { low = 0; high = 1; }
    const actualHigh = high; // Display clipping must never silently alter above-threshold statistics.
    if (positive) { low = 0; high = this.yMax ?? Math.max(high * 1.06, .1); }
    else { const padding = Math.max((high - low) * .06, .05); low -= padding; high = this.yMax ?? high + padding; }
    if (high <= low) low = high - 1;
    this.yRange = [low, high];
    const x = time => g.left + (time - state.range[0]) / span * g.plotWidth; // Wall time mapped to screen X.
    const y = value => g.top + (high - value) / (high - low) * g.plotHeight; // Chosen linear Y display range.
    ctx.save(); ctx.beginPath(); ctx.rect(g.left, g.top, g.plotWidth, g.plotHeight); ctx.clip();
    if (this.flags) {
      ctx.fillStyle = 'rgba(67, 147, 110, .12)'; // Highlight only this plot's strict any-axis exceedances.
      for (const [begin, end] of this.ranges) {
        const a = data.start + begin * data.dt; const b = data.start + end * data.dt; // Half-open full-resolution intervals.
        if (b < state.range[0] || a > state.range[1]) continue;
        const left = x(Math.max(a, state.range[0])); const right = x(Math.min(b, state.range[1]));
        ctx.fillRect(left, g.top, Math.max(.5, right - left), g.plotHeight);
      }
    }
    ctx.strokeStyle = '#edf1e9'; ctx.lineWidth = 1;
    const xStep = tickStep(span); const yStep = tickStep(high - low, 4); // Readable independently scaled linear ticks.
    for (let value = Math.ceil(state.range[0] / xStep) * xStep; value <= state.range[1] + xStep * 1e-8; value += xStep) { ctx.beginPath(); ctx.moveTo(x(value), g.top); ctx.lineTo(x(value), height - g.bottom); ctx.stroke(); }
    for (let value = Math.ceil(low / yStep) * yStep; value <= high + yStep * 1e-8; value += yStep) { ctx.beginPath(); ctx.moveTo(g.left, y(value)); ctx.lineTo(width - g.right, y(value)); ctx.stroke(); }
    for (let joint = 0; joint < 6; joint++) if (state.visible[joint]) this.drawTrace(ctx, this.series[joint], joint, first, last, x, y, g.plotWidth); // Display-only envelope, not analytic downsampling.
    if (this.threshold !== null && this.threshold >= low && this.threshold <= high) {
      ctx.strokeStyle = '#4b8a6e'; ctx.lineWidth = 1; ctx.setLineDash([5, 4]); ctx.beginPath(); ctx.moveTo(g.left, y(this.threshold)); ctx.lineTo(width - g.right, y(this.threshold)); ctx.stroke(); ctx.setLineDash([]);
    }
    ctx.restore();
    ctx.strokeStyle = '#dce4d6'; ctx.beginPath(); ctx.moveTo(g.left, g.top); ctx.lineTo(g.left, height - g.bottom); ctx.lineTo(width - g.right, height - g.bottom); ctx.stroke();
    ctx.fillStyle = '#83917d'; ctx.font = '10px Segoe UI'; ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    for (let value = Math.ceil(state.range[0] / xStep) * xStep; value <= state.range[1] + xStep * 1e-8; value += xStep) ctx.fillText(number(Math.abs(value) < xStep * 1e-8 ? 0 : value, 3), x(value), height - g.bottom + 8);
    ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    for (let value = Math.ceil(low / yStep) * yStep; value <= high + yStep * 1e-8; value += yStep) ctx.fillText(number(Math.abs(value) < yStep * 1e-8 ? 0 : value, 3), g.left - 10, y(value));
    if (this.flags) {
      const stats = thresholdDuration(this.flags, data.start, data.dt, state.range); // Every sample and all six axes, with missing duration reported separately.
      this.stats = stats;
      this.card.querySelector('.threshold-badge').textContent = stats.share === null ? 'No valid data' : `${number(stats.share * 100, 2)}% above · ${number(stats.above, 1)}s`;
      this.caption.textContent = `Shading: any of all six axes > ${number(this.threshold, 3)} ${this.spec.unit}. Visible valid time ${number(stats.valid, 2)}s; unknown ${number(stats.unknown, 2)}s.${this.yMax !== null && actualHigh > high ? ' Some values exceed Y max; they are still included in shading.' : ''}${this.threshold > high ? ' Threshold is above the displayed Y range.' : ''}`;
    } else this.caption.textContent = `${this.spec.source === 'dialPosition' ? 'Mapped dial position in robot degrees; coordinate jumps remain visible.' : 'Measured joint position; no position smoothing.'}${this.yMax !== null && actualHigh > high ? ' Some values exceed Y max.' : ''}`;
    if (this.spec.source.includes('Speed')) this.card.querySelector('.chart-subtitle').textContent = `${this.spec.subtitle} · ${state.windowMs} ms SG / stored ${Math.round(1/state.data.dt)} Hz bin mean`;
  }

  /** Draw a peak-preserving min/max path for dense data; gaps break the path and analysis still uses every sample. */
  drawTrace(ctx, channel, joint, first, last, x, y, pixels) {
    const stride = Math.max(1, Math.floor((last - first + 1) / Math.max(1, pixels * 2))); // Bound line rendering cost while retaining short peaks.
    let pen = false; // No line is connected across a missing observation.
    const point = index => { const value = channel[index]; if (value === null || !Number.isFinite(value)) { pen = false; return; } const px = x(state.data.start + index * state.data.dt); const py = y(value); if (pen) ctx.lineTo(px, py); else ctx.moveTo(px, py); pen = true; };
    ctx.beginPath(); ctx.strokeStyle = COLOURS[joint]; ctx.lineWidth = 1.15;
    for (let begin = first; begin <= last; begin += stride) {
      const end = Math.min(last + 1, begin + stride); // Current display bucket, never a smoothing window.
      let min = Infinity; let max = -Infinity; let minIndex = begin; let maxIndex = begin; let gap = false; // Preserve both extremes and their chronological order.
      for (let index = begin; index < end; index++) { const value = channel[index]; if (value === null || !Number.isFinite(value)) { gap = true; continue; } if (value < min) { min = value; minIndex = index; } if (value > max) { max = value; maxIndex = index; } }
      if (gap || stride === 1) { for (let index = begin; index < end; index++) point(index); }
      else for (const index of [...new Set([begin, minIndex, maxIndex, end - 1])].sort((a, b) => a - b)) point(index);
    }
    ctx.stroke();
  }

  /** Redraw only the lightweight linked cursor and in-progress drag brush. */
  renderOverlay() {
    const { ctx, height } = this.context(this.overlay); const g = this.geometry; // Overlay uses the same margins as the unchanged signal canvas.
    if (!g || !state.data) return;
    const x = time => g.left + (time - state.range[0]) / (state.range[1] - state.range[0]) * g.plotWidth; // Shared wall clock.
    ctx.save(); ctx.beginPath(); ctx.rect(g.left, g.top, g.plotWidth, g.plotHeight); ctx.clip();
    if (state.brush) { ctx.fillStyle = 'rgba(24,91,82,.10)'; ctx.fillRect(x(state.brush[0]), g.top, x(state.brush[1]) - x(state.brush[0]), g.plotHeight); }
    if (state.cursor !== null && state.cursor >= state.range[0] && state.cursor <= state.range[1]) { ctx.strokeStyle = '#637d6c'; ctx.lineWidth = 1; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(x(state.cursor), g.top); ctx.lineTo(x(state.cursor), height - g.bottom); ctx.stroke(); }
    ctx.restore();
  }
  /** Display six same-time probe readings; missing support is shown as an em dash, never zero. */
  renderValues() {
    const index = state.data && state.cursor !== null ? Math.round((state.cursor - state.data.start) / state.data.dt) : -1; // Nearest uniform plotted sample.
    this.valueRow.querySelectorAll('.value-chip').forEach((chip, joint) => { chip.style.opacity = state.visible[joint] ? '1' : '.35'; chip.querySelector('b').textContent = index >= 0 && index < (this.series?.[joint]?.length || 0) ? `${number(this.series[joint][index], 3)} ${this.spec.unit}` : '—'; });
  }
}

/** Initialise controls and the Layer 1 library; no external assets, telemetry or controller links exist. */
async function boot() {
  SPECS.forEach((spec, index) => charts.push(new Chart(spec, index)));
  $('help-toggle').addEventListener('click', () => { $('help').hidden = !$('help').hidden; $('help-toggle').setAttribute('aria-expanded', String(!$('help').hidden)); });
  $('search').addEventListener('input', renderLibrary);
  $('recording-position').addEventListener('input', event => { const left = Number(event.target.value); setRange([left,left+state.range[1]-state.range[0]]); });
  $('recording-overview').addEventListener('click', event => { const rect = event.currentTarget.getBoundingClientRect(); const width = state.range[1]-state.range[0]; const center = state.bounds[0]+(event.clientX-rect.left)/rect.width*(state.bounds[1]-state.bounds[0]); setRange([center-width/2,center+width/2]); });
  document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => state.data && presetRange(button.dataset.view)));
  $('reset-view').addEventListener('click', () => state.data && presetRange('settled'));
  document.querySelectorAll('.context-track').forEach(track => { // Hovering a context bar probes the same time in every signal plot.
    track.addEventListener('pointermove', event => {
      if (!state.data) return;
      const rect = track.getBoundingClientRect(); const fraction = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)); // Track edges align to the signal plot area.
      state.cursor = state.range[0] + fraction * (state.range[1] - state.range[0]); drawOverlays();
    });
    track.addEventListener('pointerleave', () => { state.cursor = null; drawOverlays(); });
  });
  for (const id of ['time-start', 'time-end']) $(id).addEventListener('change', () => setRange([Number($('time-start').value), Number($('time-end').value)]));
  COLOURS.forEach((colour, joint) => { // A single legend controls the same coloured joint in all five plots.
    const button = document.createElement('button'); button.className = 'joint-toggle'; button.setAttribute('aria-pressed', 'true'); button.title = `Show/hide joint ${joint + 1}; thresholds still consider it`;
    button.innerHTML = `<i class="joint-dot" style="background:${colour}"></i>J${joint + 1}`;
    button.addEventListener('click', () => { state.visible[joint] = !state.visible[joint]; button.classList.toggle('off', !state.visible[joint]); button.setAttribute('aria-pressed', String(state.visible[joint])); renderAll(); });
    $('joint-controls').append(button);
  });
  const response = await fetch('/api/index'); // Tiny local manifest; data payloads load on demand.
  if (!response.ok) throw new Error('Layer 1 library could not be loaded. Check the reader and intermediate data.');
  state.index = await response.json();
  if (!state.index.sides.length) throw new Error('The Layer 1 side-game library is empty.');
  renderLibrary();
  const initial = state.index.sides.some(side => side.key === state.index.defaultKey) ? state.index.defaultKey : state.index.sides[0].key; // Familiar low-travel side is the default.
  await loadSide(initial);
}

window.explorer = { state, charts, loadSide, setRange, presetRange }; // Local-only inspection/QA hook; no extra controls or data changes.
boot().catch(showError);
