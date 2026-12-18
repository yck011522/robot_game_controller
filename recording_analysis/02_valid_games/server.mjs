/** Local scatter explorer: node server.mjs --python C:/path/python.exe [--port 4320]
 * Prefer start.cmd: it reuses the activity explorer's runtime discovery/local bootstrap.
 * No npm packages; one owned warm Python process, read-only Layer 1, explicit INI saves only.
 */
import { createServer } from 'node:http';
import { readFile, stat } from 'node:fs/promises';
import { resolve, dirname, sep, extname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { gzipSync, gunzipSync } from 'node:zlib';
const root = dirname(fileURLToPath(import.meta.url)); // Static assets, settings and generated cache live here.
const args = process.argv.slice(2); // Only named pairs are accepted, never arbitrary commands or file arguments.
if (args.includes('--help')) { console.log('node server.mjs [--port 4320] [--python python.exe]'); process.exit(0); }
if (args.length%2 || args.some((v,i)=>i%2===0&&!['--port','--python'].includes(v))) throw new Error('Invalid server arguments');
const option = (name,fallback)=>args.includes(name)?args[args.indexOf(name)+1]:fallback;
const port = Number(option('--port','4320')); // Separate from the activity viewer's default 4319.
const python = option('--python',process.env.ACTIVITY_EXPLORER_PYTHON||'python'); // Supplied by launcher, no shell interpolation.
if (!Number.isInteger(port)||port<1024||port>65535) throw new Error('Invalid port');
const pending = new Map(); // Python protocol IDs to promises; all failures have a finite timeout.
const cache = new Map(); // At most eight compressed threshold responses, bounded to 24 MiB.
const inflight = new Map(); // Concurrent identical slider requests share one calculation.
let cacheBytes = 0; // Compressed byte budget, never a cache of raw time-series arrays.
let child = null; let sequence = 0; // One reader and monotonically increasing request IDs.

/** Start the persistent metrics process; reject outstanding requests if it fails. */
function ensureReader() {
  if (child) return;
  const owned = spawn(python,['-u',resolve(root,'metrics.py'),'--serve'],{cwd:root,windowsHide:true,stdio:['pipe','pipe','inherit']}); child=owned;
  const lines=createInterface({input:owned.stdout});
  lines.on('line',line=>{
    try { const reply=JSON.parse(line);const item=pending.get(reply.id);if(!item)return;pending.delete(reply.id);clearTimeout(item.timer);reply.error?item.reject(new Error(reply.error)):item.resolve(reply.result); }
    catch(error){console.error('Invalid metrics reply:',error.message);owned.kill();}
  });
  const failed=()=>{if(child===owned)child=null;for(const item of pending.values()){clearTimeout(item.timer);item.reject(new Error('Metrics reader stopped; see the launcher output'));}pending.clear();};
  owned.on('error',failed);owned.on('exit',failed);owned.stdin.on('error',()=>{});
}

/** Request settings or aggregate data; a first corpus preparation can take several minutes. */
function ask(request) {
  ensureReader();return new Promise((resolveReply,reject)=>{
    const id=++sequence;const timer=setTimeout(()=>{pending.delete(id);reject(new Error('Preparation timed out; inspect data/build_stderr.log or launcher output'));},600000);
    pending.set(id,{resolve:resolveReply,reject,timer});child.stdin.write(JSON.stringify({...request,id})+'\n');
  });
}

/** Fingerprint completed Layer 1 outputs and processing settings before serving cached classifications. */
async function fingerprint(){return JSON.stringify(await Promise.all(['../01_intermediates/data/manifest.parquet','../01_intermediates/intermediates.ini','metrics.py','../00_catalog/data/catalog.parquet'].map(async file=>{try{const s=await stat(resolve(root,file));return[s.size,s.mtimeMs];}catch(error){if(file.includes('00_catalog')&&error.code==='ENOENT')return null;throw error;}})));}

/** Cache only fixed metrics/activity summaries; rule checkboxes and cutoffs run entirely in the browser. */
async function data(speed){
  const key=`${speed}:${await fingerprint()}`;
  if(cache.has(key)){const bytes=cache.get(key);cache.delete(key);cache.set(key,bytes);return{bytes,hit:true};}
  if(inflight.has(key))return{bytes:await inflight.get(key),hit:true};
  const job=(async()=>{const result=await ask({type:'data',speed});const bytes=gzipSync(JSON.stringify(result),{level:1});cache.set(key,bytes);cacheBytes+=bytes.length;
    while(cache.size>8||cacheBytes>24*1024*1024){const oldest=cache.keys().next().value;cacheBytes-=cache.get(oldest).length;cache.delete(oldest);}return bytes;})();
  inflight.set(key,job);try{return{bytes:await job,hit:false};}finally{inflight.delete(key);}
}

/** Read a small same-origin JSON settings body; refuse cross-origin or oversized writes. */
async function readSettings(req){
  const allowed=new Set([`http://127.0.0.1:${port}`,`http://localhost:${port}`]);
  if(req.headers.origin&&!allowed.has(req.headers.origin))throw new Error('Settings saves require this local explorer');
  if(!(req.headers['content-type']||'').startsWith('application/json'))throw new Error('Settings must be JSON');
  let body='';for await(const chunk of req){body+=chunk;if(body.length>8192)throw new Error('Settings body too large');}return JSON.parse(body);
}
const types={'.html':'text/html; charset=utf-8','.mjs':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8'}; // No source data or Python files are served.
const server=createServer(async(req,res)=>{
  res.setHeader('Cache-Control','no-cache');res.setHeader('X-Content-Type-Options','nosniff');
  res.setHeader('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; base-uri 'none'");
  const json=value=>{res.setHeader('Content-Type','application/json');res.end(JSON.stringify(value));};
  try{
    const url=new URL(req.url,`http://127.0.0.1:${port}`);const path=decodeURIComponent(url.pathname);
    if(req.method==='POST'&&path==='/api/settings'){json(await ask({type:'settings',value:await readSettings(req)}));return;}
    if(!['GET','HEAD'].includes(req.method)){res.writeHead(405,{Allow:'GET, HEAD'});res.end('Only explicit settings saves accept POST');return;}
    if(path==='/health'){json({ok:true,app:'valid-games-explorer',root});return;}
    if(path==='/api/settings'){json(await ask({type:'settings'}));return;}
    if(path==='/api/progress'){try{json(JSON.parse(await readFile(resolve(root,'data/progress.json'),'utf8')));}catch{json({done:0,total:0,building:false});}return;}
    if(path==='/api/data'){
      const speed=Number(url.searchParams.get('speed')??3);if(!Number.isFinite(speed)||speed<0)throw new Error('Invalid speed threshold');
      const begin=performance.now();const result=await data(speed);const compressed=/\bgzip\b/.test(req.headers['accept-encoding']||'');const bytes=compressed?result.bytes:gunzipSync(result.bytes);
      res.setHeader('Content-Type','application/json');res.setHeader('Vary','Accept-Encoding');res.setHeader('X-Explorer-Cache',result.hit?'hit':'miss');res.setHeader('Server-Timing',`metrics;dur=${(performance.now()-begin).toFixed(1)}`);
      if(compressed)res.setHeader('Content-Encoding','gzip');res.setHeader('Content-Length',bytes.length);res.end(req.method==='HEAD'?undefined:bytes);return;
    }
    const file=resolve(root,'public',path==='/'?'index.html':path.slice(1));
    if(!file.startsWith(resolve(root,'public')+sep)||!types[extname(file)]){res.writeHead(404);res.end('Not found');return;}
    const bytes=await readFile(file);res.setHeader('Content-Type',types[extname(file)]);res.end(req.method==='HEAD'?undefined:bytes);
  }catch(error){res.writeHead(error.code==='ENOENT'?404:400,{'Content-Type':'application/json'});res.end(JSON.stringify({error:error.message}));}
});
server.on('error',error=>{console.error(error.message);child?.kill();process.exitCode=1;});
server.listen(port,'127.0.0.1',()=>console.log(`Valid side-games explorer: http://127.0.0.1:${port}`));
/** Stop only this owned Node server and its metrics process. */
function stop(){child?.kill();server.close(()=>process.exit(0));}
for(const signal of ['SIGINT','SIGTERM'])process.on(signal,stop);
process.on('exit',()=>child?.kill());
