/** Real-browser checks using Node's built-in WebSocket, fetch and assertions; no browser packages.
 * Start server: start.cmd -Port 4326 -NoBrowser
 * Start an EXISTING Chrome/Edge with a dedicated profile and --remote-debugging-port=9226.
 * Run: node tests/browser_smoke.mjs --port 4326 --debug-port 9226
 * Example browser flags: --headless=new --disable-gpu --disable-extensions --remote-debugging-port=9226 --user-data-dir=<this-folder>/data/browser-qa http://127.0.0.1:4326
 * This test closes only its debugging connection, not the browser or server.
 */
import assert from 'node:assert/strict';
import { mkdir, writeFile, readFile, readdir } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const args = process.argv.slice(2); // Explicit localhost listener/debugger ports.
const port = Number(args[args.indexOf('--port') + 1] || 4326); // Explorer under test.
const debugPort = Number(args[args.indexOf('--debug-port') + 1] || 9226); // Existing owned test browser's CDP endpoint.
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
  const deadline = Date.now() + 60000; // Large metric preparation may take a moment on slower machines.
  while (Date.now() < deadline) { if (await evaluate(expression)) return; await new Promise(resolve => setTimeout(resolve, 80)); }
  throw new Error(`Timed out waiting for ${expression}`);
}

const appRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..'); // Restore exact settings bytes after persistence checks.
const settingsPath = resolve(appRoot, 'valid_games.ini');
const originalSettings = await readFile(settingsPath);
const output = resolve(appRoot, 'data/qa');
await mkdir(resolve(output, 'downloads'), { recursive: true });
try {
  await call('Runtime.enable');await call('Page.enable');await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1100,deviceScaleFactor:1,mobile:false});
  await call('Page.reload',{ignoreCache:true});
  await waitFor('window.validGames?.state.rows.length>0 && !window.validGames.state.loading && window.validGames.state.geometry');
  assert.ok(await evaluate('window.validGames.state.rows.length')>9800);
  const metrics=await evaluate('window.validGames.state.metrics.length');
  assert.equal(await evaluate('document.querySelectorAll("input[name=axis-x]").length'),metrics);
  assert.equal(await evaluate('document.querySelectorAll("input[name=axis-y]").length'),metrics);
  assert.equal(await evaluate('document.querySelectorAll("[data-enabled]").length'),4);
  // Start from a reproducible browser-only experiment without assuming the user's saved settings are defaults.
  await evaluate('document.querySelectorAll("[data-enabled]:checked").forEach(input=>input.click());window.validGames.change("not_free_play","min_free_play_s",0);window.validGames.change("short_duration","shortfall_s",5);window.validGames.change("low_interval","min_percent",10);window.validGames.change("low_interval","speed_dps",3)');
  await waitFor('!window.validGames.state.loading && window.validGames.state.loadedSpeed===3');
  assert.equal(await evaluate('document.querySelectorAll("[data-enabled]:checked").length'),0);
  console.log('PASS: full corpus, four independent rule toggles and matching axis radio columns.');
  assert.equal(await evaluate('document.querySelectorAll("input[value=total_score]").length'),2);
  const scoreFixture=await evaluate('window.validGames.state.rows.find(r=>r.total_score>0)');
  await evaluate(`window.validGames.select(${JSON.stringify(scoreFixture.key)});document.querySelector("input[name=axis-x][value=total_score]").click()`);
  await waitFor('document.getElementById("plot-title").textContent.includes("Total score")');
  assert.equal(await evaluate('document.querySelector(".metric-details small").textContent'),'Total score');
  assert.ok(await evaluate('document.querySelector(".metric-details div").textContent.includes("points")'));
  const zeroKey=await evaluate('window.validGames.state.rows.find(r=>r.total_score===0).key');
  await evaluate(`window.validGames.select(${JSON.stringify(zeroKey)})`);
  assert.ok(await evaluate('document.querySelector(".metric-details div").textContent.includes("0 points")'));
  const unknownKey=await evaluate('window.validGames.state.rows.find(r=>r.total_score===null).key');
  await evaluate(`window.validGames.select(${JSON.stringify(unknownKey)})`);
  assert.ok(await evaluate('document.querySelector(".metric-details div").textContent.includes(String.fromCharCode(8212))'));
  console.log('PASS: score axis radios, selected-side final score, genuine zero and unknown score display.');


  await evaluate('document.querySelector("[data-enabled=short_duration]").click()');
  const shortCount=await evaluate('window.validGames.state.classified.filter(r=>r.classification.status==="excluded").length');
  assert.ok(shortCount>0);
  await evaluate('(()=>{const input=document.querySelector("[data-parameter=min_robot_deg]");input.value="500";input.dispatchEvent(new Event("input",{bubbles:true}));document.querySelector("[data-enabled=low_travel]").click();document.querySelector("[data-enabled=not_free_play]").click();document.querySelector("[data-enabled=low_interval]").click()})()');
  assert.ok(await evaluate('window.validGames.state.classified.filter(r=>r.classification.status==="excluded").length')>=shortCount);
  assert.ok(await evaluate('window.validGames.state.classified.some(r=>r.classification.status==="unknown")'));
  assert.ok(await evaluate('window.validGames.state.classified.some(r=>r.classification.reasons.length>1)'));
  console.log('PASS: live rule parameters, OR union exclusions, overlaps and unknown-data classification.');

  const before=await evaluate('window.validGames.state.rows.reduce((n,r)=>n+(r.active_s||0),0)');
  await evaluate('(()=>{const input=document.querySelector("[data-parameter=speed_dps]");input.value="4.3";input.dispatchEvent(new Event("input",{bubbles:true}))})()');
  await waitFor('!window.validGames.state.loading && window.validGames.state.loadedSpeed===4.3');
  assert.ok(await evaluate('window.validGames.state.rows.reduce((n,r)=>n+(r.active_s||0),0)')<=before);
  await evaluate('window.validGames.change("low_interval","speed_dps",5);window.validGames.change("low_interval","speed_dps",3.7);window.validGames.change("low_interval","speed_dps",4.1)');
  await waitFor('!window.validGames.state.loading && window.validGames.state.loadedSpeed===4.1');
  console.log('PASS: cached activity-threshold updates are monotonic and rapid changes preserve the newest cutoff.');

  await evaluate('document.querySelector("input[name=axis-x][value=dial_speed_p98_dps]").click();document.querySelector("input[name=axis-y][value=lead_p98_deg]").click()');
  await waitFor('document.getElementById("plot-title").textContent.includes("P98 dial speed") && document.getElementById("plot-title").textContent.includes("P98 absolute lead")');
  assert.ok(await evaluate('window.validGames.state.points.length')>9000);
  await evaluate('window.validGames.change("scatter","x","duration_shortfall_s");window.validGames.change("scatter","x_scale","log1p")');
  await waitFor('window.validGames.state.points.every(p=>Number.isFinite(p.px)&&Number.isFinite(p.py))');
  await evaluate('window.validGames.change("scatter","x","total_dial_travel_deg");window.validGames.change("scatter","x_scale","linear");window.validGames.change("scatter","y","active_share_pct")');
  await evaluate('document.getElementById("overlay").scrollIntoView({block:"center"})');
  await new Promise(resolve=>setTimeout(resolve,150));
  const point=await evaluate('(()=>{const s=window.validGames.state;const p=[...s.points].sort((a,b)=>b.px-a.px)[0];const r=document.getElementById("overlay").getBoundingClientRect();return{x:r.left+p.px,y:r.top+p.py}})()');
  await call('Input.dispatchMouseEvent',{type:'mouseMoved',...point});
  assert.equal(await evaluate('document.getElementById("tooltip").hidden'),false);
  await call('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',buttons:1,clickCount:1,...point});
  await call('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',buttons:0,clickCount:1,...point});
  assert.equal(await evaluate('document.getElementById("selection-key").textContent'),await evaluate('window.validGames.state.selected'));
  const box=await evaluate('(()=>{const r=document.getElementById("overlay").getBoundingClientRect();return{x:r.left,y:r.top,w:r.width,h:r.height}})()');
  await call('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',buttons:1,clickCount:1,x:box.x+box.w*.3,y:box.y+box.h*.3});
  await call('Input.dispatchMouseEvent',{type:'mouseMoved',button:'left',buttons:1,x:box.x+box.w*.7,y:box.y+box.h*.7});
  await call('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',buttons:0,clickCount:1,x:box.x+box.w*.7,y:box.y+box.h*.7});
  assert.ok(await evaluate('window.validGames.state.zoom!==null'));
  await evaluate('document.getElementById("reset-zoom").click()');
  assert.equal(await evaluate('window.validGames.state.zoom'),null);
  console.log('PASS: P98 radio choices, signed logarithmic axes, actual scatter hover/click and rectangle zoom.');

  await evaluate('document.getElementById("search").value="2026-09-27_16-31-14_a";document.getElementById("search").dispatchEvent(new Event("input",{bubbles:true}))');
  assert.equal(await evaluate('document.querySelectorAll("#results button").length'),1);
  await evaluate('document.querySelector("#results button").click()');
  await evaluate('document.getElementById("save").click()');
  await waitFor('document.getElementById("status").textContent.includes("Settings saved")');
  const saved=await(await fetch(base+'/api/settings')).json();assert.equal(saved.low_interval.speed_dps,4.1);assert.equal(saved.short_duration.enabled,true);
  await evaluate('window.validGames.change("short_duration","shortfall_s",25);document.getElementById("reload-settings").click()');
  await waitFor('!window.validGames.state.loading && window.validGames.state.settings.short_duration.shortfall_s===5');
  const invalid=await fetch(base+'/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...saved,extra:{}})});assert.equal(invalid.status,400);
  assert.equal((await fetch(base+'/api/settings',{method:'POST',headers:{'Content-Type':'application/json',Origin:'https://outside.example'},body:JSON.stringify(saved)})).status,400);
  await call('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:resolve(output,'downloads')});
  await evaluate('document.getElementById("export").click()');
  const deadline=Date.now()+10000;let downloads=[];
  while(Date.now()<deadline){downloads=(await readdir(resolve(output,'downloads'))).filter(n=>n.endsWith('.csv'));if(downloads.length)break;await new Promise(resolve=>setTimeout(resolve,100));}
  assert.ok(downloads.length);const csv=await readFile(resolve(output,'downloads',downloads[0]),'utf8');assert.ok(csv.startsWith('game_id,side,classification,'));assert.equal(csv.trim().split('\n').length,await evaluate('window.validGames.state.rows.length')+1);
  console.log('PASS: side search, explicit INI save/reload, validation and same-origin saves, CSV classification export.');

  await evaluate('window.scrollTo(0,0)');await new Promise(resolve=>setTimeout(resolve,150));
  const layout=await call('Page.getLayoutMetrics');const screenshot=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,clip:{x:0,y:0,width:1440,height:layout.cssContentSize.height,scale:1}});await writeFile(resolve(output,'desktop.png'),Buffer.from(screenshot.data,'base64'));
  await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await new Promise(resolve=>setTimeout(resolve,200));
  assert.ok(await evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'));
  const mobile=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await writeFile(resolve(output,'mobile.png'),Buffer.from(mobile.data,'base64'));
  await call('Emulation.clearDeviceMetricsOverride');
  assert.equal((await fetch(base+'/metrics.py')).status,404);assert.equal((await fetch(base+'/data/speeds.f32')).status,404);assert.equal((await fetch(base+'/api/data',{method:'POST'})).status,405);
  assert.equal(exceptions.length,0,JSON.stringify(exceptions));console.log('PASS: responsive 390px layout, private cache/source files blocked, no browser exceptions.');
} finally { await writeFile(settingsPath,originalSettings);socket.close(); }
