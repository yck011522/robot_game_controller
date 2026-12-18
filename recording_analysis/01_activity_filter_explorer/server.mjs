/** Local Node server with one warm Python Parquet reader and bounded compressed response cache.
 * node server.mjs --python C:/path/python.exe
 * node server.mjs --port 4320 --python C:/path/python.exe
 * start.cmd locates/bootstraps the runtimes automatically; no npm packages are required.
 */
import { createServer } from 'node:http';
import { readFile, stat } from 'node:fs/promises';
import { dirname, resolve, sep, extname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { gzipSync, gunzipSync } from 'node:zlib';

const root = dirname(fileURLToPath(import.meta.url)); // All public assets and the reader are app-local.
const dataRoot = resolve(root, '../01_intermediates/data'); // Read-only telemetry source.
const args = process.argv.slice(2); // Optional port and explicit Python executable.
if (args.includes('--help')) { console.log('node server.mjs [--port 4319] [--python python.exe]'); process.exit(0); }
if (args.length % 2 || args.some((v, i) => i % 2 === 0 && !['--port', '--python'].includes(v))) throw new Error('Invalid server arguments');
const option = (name, fallback) => args.includes(name) ? args[args.indexOf(name) + 1] : fallback; // Read a validated option pair.
const port = Number(option('--port', '4319')); // Loopback only; another port may be supplied for testing.
const python = option('--python', process.env.ACTIVITY_EXPLORER_PYTHON || 'python'); // Launcher supplies a verified interpreter.
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('Invalid port');
const cache = new Map(); // LRU of gzip buffers, never raw tables or unbounded per-side objects.
const inflight = new Map(); // Deduplicate simultaneous requests for the same source/range.
const pending = new Map(); // Reader request ID -> bounded-lifetime promise.
const MAX_CACHE_BYTES = 48 * 1024 * 1024; // Maximum compressed response memory.
const MAX_CACHE_ENTRIES = 12; // Small views should not accumulate across an entire browsing session.
let cacheBytes = 0; // Exact buffer bytes counted for LRU eviction.
let reader = null; // One lazily started Python subprocess, closed with the Node server.
let sequence = 0; // Monotonic reader protocol request identifier.

/** Start the persistent reader; reject outstanding requests on failure so retries never hang. */
function ensureReader() {
  if (reader) return;
  const child = spawn(python, ['-u', resolve(root, 'reader.py'), '--serve'], { cwd: root, windowsHide: true, stdio: ['pipe', 'pipe', 'inherit'] });
  reader = child;
  const lines = createInterface({ input: child.stdout }); // JSON-line responses remain framed across arbitrary pipe chunks.
  lines.on('line', line => {
    try {
      const message = JSON.parse(line); const item = pending.get(message.id);
      if (!item) return;
      pending.delete(message.id); clearTimeout(item.timer);
      if (message.error) item.reject(new Error(message.error)); else item.resolve(message.result);
    } catch (error) { console.error('Invalid reader response:', error.message); child.kill(); }
  });
  const failed = error => { // A single failed child cannot leave any HTTP promise unresolved.
    if (reader === child) reader = null;
    for (const item of pending.values()) { clearTimeout(item.timer); item.reject(new Error(`Python reader stopped: ${error?.message || 'process exited'}`)); }
    pending.clear();
  };
  child.on('error', failed); child.on('exit', () => failed());
  child.stdin.on('error', () => {}); // Exit handler reports broken pipes to all callers.
}

/** Send one small request to the warm Python process; no shell command interpolation is used. */
function ask(request) {
  ensureReader();
  return new Promise((resolveReply, reject) => {
    const id = ++sequence; // Reader replies may arrive after HTTP requests have been superseded.
    const timer = setTimeout(() => { pending.delete(id); reject(new Error('Layer 1 read timed out')); }, 60000);
    pending.set(id, { resolve: resolveReply, reject, timer });
    reader.stdin.write(JSON.stringify({ ...request, id }) + '\n');
  });
}

/** Fingerprint producer outputs before using a response cache; missing optional streams are explicit. */
async function fingerprint(key) {
  const files = [resolve(dataRoot, 'manifest.parquet'), resolve(dataRoot, '../intermediates.ini'), resolve(root, '../00_catalog/data/catalog.parquet')];
  if (key) {
    const game = key.slice(0, -2); const side = key.slice(-1); const [date, clock] = game.split('_');
    for (const dataset of ['haptic_20hz', 'robot_20hz', 'controller']) files.push(resolve(dataRoot, dataset, `date=${date}`, `${clock}_${side}.parquet`));
    files.push(resolve(dataRoot, 'state_intervals', `date=${date}`, `${clock}.parquet`));
  }
  return JSON.stringify(await Promise.all(files.map(async path => { try { const s = await stat(path); return [s.size, s.mtimeMs]; } catch { return null; } })));
}

/** Obtain a gzip response and maintain a size- and entry-bounded LRU; concurrent identical reads share work. */
async function payload(key, request) {
  const signature = await fingerprint(request.key); const cacheKey = key + signature;
  if (cache.has(cacheKey)) { const value = cache.get(cacheKey); cache.delete(cacheKey); cache.set(cacheKey, value); return { bytes: value, hit: true }; }
  if (inflight.has(cacheKey)) return { bytes: await inflight.get(cacheKey), hit: true };
  const job = (async () => {
    const result = await ask(request); const bytes = gzipSync(JSON.stringify(result), { level: 1 });
    cache.set(cacheKey, bytes); cacheBytes += bytes.length;
    while (cache.size > MAX_CACHE_ENTRIES || cacheBytes > MAX_CACHE_BYTES) { const oldest = cache.keys().next().value; cacheBytes -= cache.get(oldest).length; cache.delete(oldest); }
    return bytes;
  })();
  inflight.set(cacheKey, job);
  try { return { bytes: await job, hit: false }; } finally { inflight.delete(cacheKey); }
}

const types = { '.html': 'text/html; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8' }; // Public assets only.
const server = createServer(async (req, res) => {
  res.setHeader('X-Content-Type-Options', 'nosniff'); res.setHeader('Cache-Control', 'no-cache');
  res.setHeader('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'");
  if (!['GET', 'HEAD'].includes(req.method)) { res.writeHead(405, { Allow: 'GET, HEAD' }); res.end('Read-only server'); return; }
  try {
    const url = new URL(req.url, `http://127.0.0.1:${port}`); const path = decodeURIComponent(url.pathname);
    if (path === '/health') { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify({ ok: true, app: 'activity-filter-explorer', root })); return; }
    let request = null; // Only two API routes can reach Python; no arbitrary file or command arguments.
    if (path === '/api/index') request = { type: 'index' };
    if (path.startsWith('/api/side/')) {
      const key = path.slice(10); if (!/^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_[ab]$/.test(key)) throw new Error('Invalid side key');
      if ([...url.searchParams.keys()].some(k => !['start', 'end'].includes(k))) throw new Error('Invalid range parameter');
      request = { type: 'side', key };
      for (const name of ['start', 'end']) if (url.searchParams.has(name)) { const value = Number(url.searchParams.get(name)); if (!Number.isFinite(value)) throw new Error('Invalid time range'); request[name] = value; }
    }
    if (request) {
      const begin = performance.now(); const result = await payload(JSON.stringify(request), request);
      const acceptsGzip = /\bgzip\b/.test(req.headers['accept-encoding'] || ''); const bytes = acceptsGzip ? result.bytes : gunzipSync(result.bytes);
      res.setHeader('Content-Type', 'application/json; charset=utf-8'); res.setHeader('Vary', 'Accept-Encoding');
      res.setHeader('X-Explorer-Cache', result.hit ? 'hit' : 'miss'); res.setHeader('Server-Timing', `source;dur=${(performance.now()-begin).toFixed(1)}`);
      if (acceptsGzip) res.setHeader('Content-Encoding', 'gzip');
      res.setHeader('Content-Length', bytes.length); res.end(req.method === 'HEAD' ? undefined : bytes); return;
    }
    const target = resolve(root, 'public', path === '/' ? 'index.html' : path.slice(1));
    if (!target.startsWith(resolve(root, 'public') + sep) || !types[extname(target)]) { res.writeHead(404); res.end('Not found'); return; }
    const bytes = await readFile(target); res.setHeader('Content-Type', types[extname(target)]); res.end(req.method === 'HEAD' ? undefined : bytes);
  } catch (error) { if (!res.headersSent) res.writeHead(400, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ error: error.message })); }
});
server.on('error', error => { console.error(error.message); reader?.kill(); process.exitCode = 1; });
server.listen(port, '127.0.0.1', () => console.log(`Activity filter explorer: http://127.0.0.1:${port}\nLayer 1 data; fixed precomputed speeds.`));
/** Close this server and its owned reader without touching other listeners or source files. */
function stop() { reader?.kill(); server.close(() => process.exit(0)); }
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, stop);
process.on('exit', () => reader?.kill());
