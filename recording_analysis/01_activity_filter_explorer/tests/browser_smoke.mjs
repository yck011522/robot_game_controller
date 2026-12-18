/** Real-browser checks using Node's built-in WebSocket, fetch and assertions; no browser packages.
 * Start server: start.cmd -Port 4323 -NoBrowser
 * Start an EXISTING Chrome/Edge with a dedicated profile and --remote-debugging-port=9224.
 * Run: node tests/browser_smoke.mjs --port 4323 --debug-port 9225
 * Example browser flags: --headless=new --disable-gpu --disable-extensions --remote-debugging-port=9224 --user-data-dir=<this-folder>/data/browser-qa http://127.0.0.1:4320
 * This test closes only its debugging connection, not the browser or server.
 */
import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const args = process.argv.slice(2); // Explicit localhost listener/debugger ports.
const port = Number(args[args.indexOf('--port') + 1] || 4320); // Explorer under test.
const debugPort = Number(args[args.indexOf('--debug-port') + 1] || 9224); // Existing owned test browser's CDP endpoint.
const base = `http://127.0.0.1:${port}`; // No external application or remote data source involved.
const targets = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json(); // Select only this explorer's page.
const target = targets.find(item => item.type === 'page' && item.url.startsWith(base));
assert.ok(target, 'Open the explorer in the dedicated debugging browser first');
const socket = new WebSocket(target.webSocketDebuggerUrl); // Standard Chrome DevTools Protocol transport.
await new Promise((resolve, reject) => { socket.addEventListener('open', resolve, { once: true }); socket.addEventListener('error', reject, { once: true }); });
let sequence = 0; // Match request IDs to CDP replies.
const pending = new Map(); // Outstanding command promises.
const exceptions = []; // Browser-side runtime errors from this page.
socket.addEventListener('message', event => {
  const message = JSON.parse(event.data); // CDP command result or event.
  if (message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails);
  if (message.id && pending.has(message.id)) { const item = pending.get(message.id); pending.delete(message.id); if (message.error) item.reject(new Error(message.error.message)); else item.resolve(message.result); }
});

/** Send one CDP command and return its matching result. */
function call(method, params = {}) {
  return new Promise((resolve, reject) => { const id = ++sequence; pending.set(id, { resolve, reject }); socket.send(JSON.stringify({ id, method, params })); });
}
/** Evaluate an expression in the actual page; propagate browser exceptions rather than hiding them. */
async function evaluate(expression) {
  const result = await call('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); // Await page-side loading helpers when needed.
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text + ': ' + result.exceptionDetails.exception?.description);
  return result.result?.value;
}
/** Poll a browser condition with a finite deadline; each wait leaves the Node event loop responsive. */
async function waitFor(expression) {
  const deadline = Date.now() + 15000; // Large copied payloads may take a moment on slower machines.
  while (Date.now() < deadline) { if (await evaluate(expression)) return; await new Promise(resolve => setTimeout(resolve, 80)); }
  throw new Error(`Timed out waiting for ${expression}`);
}

try {
  await call('Runtime.enable'); await call('Page.enable'); await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1100,deviceScaleFactor:1,mobile:false}); await call('Page.reload', { ignoreCache: true });
  await waitFor('window.explorer?.state.ready && window.explorer.charts[1].stats');
  assert.equal(await evaluate('window.explorer.charts.length'), 5);
  assert.equal(await evaluate('window.explorer.state.windowMs'), 500);
  assert.equal(await evaluate('window.explorer.state.data.dt'), .05);
  assert.ok(await evaluate('window.explorer.state.index.sides.length') > 9000);
  assert.ok(await evaluate('document.querySelectorAll(".side-card").length') <= 66);
  assert.equal(await evaluate('document.getElementById("sg-range")'), null);
  assert.equal(await evaluate('document.querySelectorAll(".context-track").length'), 3);
  console.log('PASS: full corpus, bounded library DOM, five plots, fixed Layer 1 speeds and three context bars.');

  const oldAbove = await evaluate('window.explorer.charts[1].stats.above');
  await evaluate('window.explorer.charts[1].setThreshold(5)');
  assert.ok(await evaluate('window.explorer.charts[1].stats.above') <= oldAbove);
  const preserved = await evaluate('window.explorer.charts[1].stats.above');
  await evaluate('(()=>{const cap=document.querySelector("#chart-dial-speed .y-control input");cap.value="10";cap.dispatchEvent(new Event("input",{bubbles:true}));document.querySelector(".joint-toggle").click()})()');
  assert.equal(await evaluate('window.explorer.charts[1].stats.above'), preserved);
  await evaluate('document.querySelector(".joint-toggle").click()');
  console.log('PASS: independent full-resolution thresholds, unchanged by Y limits or hidden traces.');

  await evaluate('window.explorer.charts[0].overlay.scrollIntoView({block:"center"})');
  const originalRange = await evaluate('window.explorer.state.range');
  const box = await evaluate('(()=>{const b=window.explorer.charts[0].overlay.getBoundingClientRect();return {x:b.left,y:b.top,w:b.width,h:b.height}})()');
  const y = box.y + box.h / 2; // Actual pointer event tests, not just calls to the zoom helper.
  await call('Input.dispatchMouseEvent', { type:'mouseMoved',x:box.x+box.w*.3,y });
  assert.ok(await evaluate('document.getElementById("probe-clock").textContent.includes("Probe:")'));
  await call('Input.dispatchMouseEvent', {type:'mousePressed',button:'left',buttons:1,clickCount:1,x:box.x+box.w*.3,y});
  await call('Input.dispatchMouseEvent', {type:'mouseMoved',button:'left',buttons:1,x:box.x+box.w*.7,y});
  await call('Input.dispatchMouseEvent', {type:'mouseReleased',button:'left',buttons:0,clickCount:1,x:box.x+box.w*.7,y});
  assert.ok(await evaluate('window.explorer.state.range[1]-window.explorer.state.range[0]') < (originalRange[1]-originalRange[0])*.6);
  await evaluate('window.explorer.presetRange("settled")'); await waitFor('window.explorer.state.ready');
  console.log('PASS: actual pointer hover, linked drag zoom and reset.');

  const presets = await evaluate('window.explorer.state.index.sides.filter(s=>s.group!=="custom").map(s=>s.key)');
  const loadTimes = [];
  for (const key of presets) {
    await evaluate(`window.explorer.loadSide(${JSON.stringify(key)})`); await waitFor('window.explorer.state.ready');
    assert.equal(await evaluate('window.explorer.state.key'), key);
    assert.equal(await evaluate('window.explorer.charts[1].threshold'), 5);
    assert.ok(await evaluate('window.explorer.charts[1].series.some(c=>c.some(Number.isFinite))'));
    loadTimes.push(await evaluate('window.explorer.state.lastLoadMs'));
  }
  console.log('PASS: six pinned sides; load/parse/attach times ms:',loadTimes.map(Math.round));

  await evaluate('window.explorer.loadSide("2026-08-09_14-47-00_a")'); await waitFor('window.explorer.state.ready');
  assert.deepEqual(await evaluate('[...new Set([...document.querySelectorAll("#practice-strip .context-block")].map(el=>el.dataset.value))].sort()'), ['free','p1','p2','p3','p4','p5','p6']);
  await evaluate('document.getElementById("search").value="2026-08-09";document.getElementById("search").dispatchEvent(new Event("input",{bubbles:true}))');
  assert.ok(await evaluate('document.querySelectorAll(".side-card").length') > 1);
  assert.ok(await evaluate('document.querySelectorAll(".side-card").length') <= 66);
  await evaluate('document.getElementById("search").value="2026-08-09_14-47-00_a";document.getElementById("search").dispatchEvent(new Event("input",{bubbles:true}))');
  assert.equal(await evaluate('document.querySelectorAll(".side-card").length'),1);
  await evaluate('document.getElementById("search").value="";document.getElementById("search").dispatchEvent(new Event("input",{bubbles:true}))');

  // Pick the known long-paused case and navigate outside its initially loaded slice.
  await evaluate('window.explorer.loadSide("2026-08-25_11-57-29_b")'); await waitFor('window.explorer.state.ready');
  const longBounds = await evaluate('window.explorer.state.bounds');
  assert.ok(longBounds[1]-longBounds[0] > 3600);
  await evaluate(`window.explorer.setRange([${longBounds[0]+1000},${longBounds[0]+1060}])`);
  await waitFor(`window.explorer.state.ready && Math.abs(window.explorer.state.data.start-${longBounds[0]+1000})<.1`);
  assert.ok(await evaluate('window.explorer.state.data.count') <= 1202);
  const paused = await evaluate('window.explorer.state.data.phases.find(p=>p.paused)');
  assert.ok(paused);
  await evaluate(`window.explorer.setRange([${paused.start+1},${paused.start+61}])`); await waitFor('window.explorer.state.ready');
  assert.ok(await evaluate('window.explorer.charts[4].series.some(c=>c.some(Number.isFinite))'));
  console.log('PASS: bounded range reads in a long recording; robot speeds remain available during pauses.');

  // Rapid switching must not let a slower old side or range overwrite the newest selection.
  await evaluate('window.explorer.loadSide("2026-08-25_11-57-29_b");window.explorer.loadSide("2026-09-27_16-31-14_a")');
  await waitFor('window.explorer.state.ready && window.explorer.state.data.meta.key==="2026-09-27_16-31-14_a"');
  const output = resolve(dirname(fileURLToPath(import.meta.url)), '../data/qa');
  await mkdir(output,{recursive:true});
  await new Promise(resolve=>setTimeout(resolve,150));
  await evaluate('window.scrollTo(0,0)');
  await new Promise(resolve=>setTimeout(resolve,100));
  const metrics = await call('Page.getLayoutMetrics');
  const screenshot = await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,clip:{x:0,y:0,width:1440,height:metrics.cssContentSize.height,scale:1}});
  await writeFile(resolve(output,'desktop.png'),Buffer.from(screenshot.data,'base64'));
  await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  await new Promise(resolve=>setTimeout(resolve,200));
  assert.ok(await evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'));
  await call('Emulation.clearDeviceMetricsOverride');
  assert.equal((await fetch(base+'/reader.py')).status,404);
  assert.equal((await fetch(base+'/api/side/invalid')).status,400);
  assert.equal((await fetch(base+'/health',{method:'POST'})).status,405);
  assert.equal(exceptions.length,0,JSON.stringify(exceptions));
  console.log('PASS: stale-response protection, responsive layout, read-only routes and no browser exceptions.');
} finally { socket.close(); }
