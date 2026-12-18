/** Interactive side-level scatter explorer. Fixed metrics come from Layer 1; only rule controls run locally. */
import {RULES,classify} from './rules.mjs';
const $=id=>document.getElementById(id); // Fixed document element lookup.
const COLOURS={retained:'#1e8768',excluded:'#d5654d',unknown:'#8d96a0'}; // Same status colours in scatter, totals and lists.
const state={settings:null,saved:null,rows:[],classified:[],metrics:[],loadedSpeed:null,sequence:0,selected:null,zoom:null,points:[],geometry:null,drag:null,hover:null,loading:true}; // Current session only; Save settings is explicit.
let speedTimer=null;let progressTimer=null;let frame=null; // Debounce backend queries and merge canvas redraws.
const PARAMETERS={
  not_free_play:[['min_free_play_s','Minimum unpaused free play','s',60,.1]],
  short_duration:[['shortfall_s','Shortfall greater than','s',60,.1]],
  low_travel:[['min_robot_deg','Total dial travel below','robot deg',2000,1]],
  low_interval:[['speed_dps','Any dial speed above','dial deg/s',20,.1],['min_percent','Active share below','%',100,.1]],
}; // Numeric inputs can exceed slider ranges except the percentage, which is bounded to 0..100.
const DESCRIPTIONS={not_free_play:'No confirmed entry after practice, or less observed unpaused free play than the minimum. Zero means entry alone.',short_duration:'Configured time minus unpaused play, including practice. Equality passes.',low_travel:'Whole-recording position travel across all six dials. Gaps and stage changes are not bridged. Start at 0 until you choose a threshold.',low_interval:'Union of intervals with any dial above the physical dial-speed threshold. Denominator: valid unpaused-play speed duration.'};
const format=(value,digits=2)=>Number.isFinite(value)?value.toLocaleString(undefined,{maximumFractionDigits:digits}):'\u2014';
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clone=value=>JSON.parse(JSON.stringify(value));

/** Fetch API JSON and surface the reader's actionable error instead of substituting empty metrics. */
async function api(path,options){const response=await fetch(path,options);const value=await response.json();if(!response.ok)throw new Error(value.error||`Request failed (${response.status})`);return value;}
/** Report failures without hiding selected thresholds or modifying the saved configuration. */
function showError(error){$('error').hidden=false;$('error').textContent=error.message||String(error);$('status').textContent='Needs attention';state.loading=false;dirty();}
/** Enable settings persistence only after a complete data response; experiments remain unsaved by default. */
function dirty(){const changed=JSON.stringify(state.settings)!==JSON.stringify(state.saved);$('save-state').textContent=changed?'Unsaved settings':'Saved settings';$('save').disabled=!changed||state.loading;$('export').disabled=!state.rows.length||state.loading;}

/** Build the four rule cards once; their checkboxes are independent from the scatter axis choice. */
function renderRules(){
  $('rules').replaceChildren();
  for(const[id,label]of RULES){
    const section=document.createElement('div');section.className='rule';section.dataset.rule=id;
    section.innerHTML=`<label class="rule-title"><input type="checkbox" data-enabled="${id}">${escape(label)}</label><p class="description">${escape(DESCRIPTIONS[id])}</p>`;
    const toggle=section.querySelector('input');toggle.checked=state.settings[id].enabled;toggle.addEventListener('change',()=>change(id,'enabled',toggle.checked));
    for(const[key,label,unit,max,step]of PARAMETERS[id]){
      const control=document.createElement('div');control.innerHTML=`<label class="parameter">${escape(label)}<span><input type="number" min="0" step="${step}" aria-label="${escape(label)}" data-parameter="${key}"> ${unit}</span></label><input type="range" min="0" max="${max}" step="${step}" aria-label="${escape(label)} slider">`;
      const number=control.querySelector('input[type=number]');const slider=control.querySelector('input[type=range]');
      number.value=state.settings[id][key];slider.max=Math.max(max,number.value);slider.value=number.value;if(key==='min_percent')number.max=100;
      const update=value=>{if(value===''||!Number.isFinite(Number(value))||Number(value)<0)return;let parsed=Number(value);if(key==='min_percent')parsed=Math.min(100,parsed);number.value=parsed;slider.max=Math.max(max,parsed);slider.value=parsed;change(id,key,parsed);};
      number.addEventListener('input',()=>update(number.value));slider.addEventListener('input',()=>update(slider.value));section.append(control);
    }
    const count=document.createElement('p');count.className='rule-count';section.append(count);$('rules').append(section);
  }
}

/** Render matching ordered X/Y radio columns with units and zero-preserving scale options. */
function renderAxes(){
  $('axes').replaceChildren();
  for(const axis of ['x','y']){
    const field=document.createElement('fieldset');const legend=document.createElement('legend');legend.textContent=axis.toUpperCase()+' axis';field.append(legend);
    const list=document.createElement('div');list.className='metric-list';let group=null;
    for(const metric of state.metrics){
      if(metric.group!==group){group=metric.group;const heading=document.createElement('div');heading.className='axis-group';heading.textContent=group;list.append(heading);}
      const label=document.createElement('label');label.className='metric-option';label.innerHTML=`<input type="radio" name="axis-${axis}" value="${metric.id}"><span>${escape(metric.label)}</span><small>${escape(metric.unit)}</small>`;
      const radio=label.querySelector('input');radio.checked=state.settings.scatter[axis]===metric.id;radio.addEventListener('change',()=>change('scatter',axis,metric.id));list.append(label);
    }
    const scale=document.createElement('label');scale.className='scale';scale.innerHTML='Scale <select><option value="linear">Linear</option><option value="log1p">Signed log(1+|x|)</option></select>';
    scale.querySelector('select').value=state.settings.scatter[axis+'_scale'];scale.querySelector('select').addEventListener('change',event=>change('scatter',axis+'_scale',event.target.value));field.append(list,scale);$('axes').append(field);
  }
}

/** Apply a parameter locally; only the speed cutoff needs a cached-distribution request to Python. */
function change(section,key,value){
  state.settings[section][key]=value;
  if(section==='scatter')state.zoom=null;
  if(section==='low_interval'&&key==='speed_dps'){
    ++state.sequence;clearTimeout(speedTimer);state.loading=true;$('status').textContent='Updating activity at the selected speed threshold?';
    speedTimer=setTimeout(loadData,220);
  }
  update();dirty();
}

/** Poll progress while the first metric build is running; normal threshold queries need no rebuild. */
function startProgress(){clearInterval(progressTimer);progressTimer=setInterval(async()=>{try{const p=await api('/api/progress');$('progress').textContent=p.building?`Preparing ${format(p.done,0)} / ${format(p.total,0)} sides`:'';}catch{}},700);}

/** Read just one row per side at the selected speed cutoff; ignore any superseded response. */
async function loadData(){
  const generation=++state.sequence;const begin=performance.now();state.loading=true;dirty();startProgress();
  try{
    const data=await api(`/api/data?speed=${encodeURIComponent(state.settings.low_interval.speed_dps)}`);
    if(generation!==state.sequence)return;
    state.rows=data.rows;state.metrics=data.metrics;state.loadedSpeed=data.speedDps;state.loading=false;state.lastLoadMs=performance.now()-begin;
    if(!$('axes').children.length)renderAxes();
    if(!state.selected)state.selected=state.rows.find(row=>row.key==='2026-09-27_16-31-14_a')?.key||state.rows[0]?.key;
    $('status').textContent=`${format(state.rows.length,0)} team-game sides / Layer 1 metrics / ${format(state.lastLoadMs,0)} ms load`;
    $('error').hidden=true;clearInterval(progressTimer);$('progress').textContent='';update();dirty();window.explorerReady=true;
  }catch(error){if(generation===state.sequence){clearInterval(progressTimer);showError(error);}}
}

/** Reclassify points immediately, preserving unknown activity during an in-flight threshold update. */
function update(){
  if(!state.settings)return;
  const stale=state.loadedSpeed!==state.settings.low_interval.speed_dps;
  const rows=stale?state.rows.map(row=>({...row,active_share_pct:null,active_s:null})):state.rows;
  const result=classify(rows,state.settings);state.classified=result.rows;
  const missing=result.rows.filter(row=>!Number.isFinite(row[state.settings.scatter.x])||!Number.isFinite(row[state.settings.scatter.y])).length;
  $('summary').innerHTML=[['All sides',result.rows.length,'total'],['Passes enabled rules',result.counts.retained,'retained-total'],['Excluded (union)',result.counts.excluded,'excluded-total'],['Unknown',result.counts.unknown,'total'],['Missing axis values',missing,'total']].map(([label,count,css])=>`<article class="${css}">${label}<strong>${format(count,0)}</strong><span>${result.rows.length?format(count/result.rows.length*100,1):0}% of sides</span></article>`).join('');
  for(const[id]of RULES){const section=document.querySelector(`[data-rule="${id}"]`);section?.classList.toggle('disabled',!state.settings[id].enabled);if(section)section.querySelector('.rule-count').textContent=`${format(result.matches[id],0)} matches; ${format(result.unique[id],0)} sides have this as their sole enabled exclusion reason.`;}
  renderResults();renderSelected();scheduleDraw();
}

/** Keep corpus search results bounded; selecting a side never requires time-series transfer. */
function renderResults(){
  const query=$('search').value.trim().toLowerCase();const matches=state.classified.filter(row=>`${row.key} ${row.game_id} ${row.side}`.toLowerCase().includes(query));
  $('results').replaceChildren();
  for(const row of matches.slice(0,40)){const button=document.createElement('button');button.className=row.classification.status;button.innerHTML=`${escape(row.key)}<small>${escape(row.classification.status)} / travel ${format(row.total_dial_travel_deg)} robot deg / active ${format(row.active_share_pct)}%</small>`;button.addEventListener('click',()=>select(row.key));$('results').append(button);}
  const note=document.createElement('p');note.className='muted';note.textContent=`Showing ${Math.min(40,matches.length)} of ${format(matches.length,0)} matching sides`;$('results').append(note);
}

/** Select a plotted or searched side and expose every metric plus the exact active exclusion reasons. */
function select(key){state.selected=key;renderSelected();scheduleDraw();}
function renderSelected(){
  const row=state.classified.find(row=>row.key===state.selected);if(!row){$('selected').textContent='Choose a side after loading finishes.';return;}
  $('selection-key').textContent=row.key;
  const labels=ids=>ids.map(id=>RULES.find(r=>r[0]===id)[1]).join(', ');
  $('selected').innerHTML=`<div class="selected-status" style="color:${COLOURS[row.classification.status]}">${escape(row.classification.status==='retained'?'Passes all enabled rules':row.classification.status==='excluded'?'Excluded':'Unknown')}</div><div class="rule-details">${row.classification.reasons.length?'Reasons: '+escape(labels(row.classification.reasons)):'No enabled exclusion matched.'}${row.classification.unknown.length?'<br>Unknown enabled rules: '+escape(labels(row.classification.unknown)):''}<br>Confirmed free-play entry: ${row.entered_free===null?'unknown':row.entered_free?'yes':'no'}</div><div class="metric-details">${state.metrics.map(metric=>`<div><small>${escape(metric.label)}</small>${format(row[metric.id],3)} ${escape(metric.unit)}</div>`).join('')}</div>`;
}

/** Preserve zeros and negative shortfalls when a logarithmic display is selected. */
const transform=(value,scale)=>scale==='log1p'?Math.sign(value)*Math.log1p(Math.abs(value)):value;
const inverse=(value,scale)=>scale==='log1p'?Math.sign(value)*Math.expm1(Math.abs(value)):value;
/** Combine repeated updates into one canvas frame; threshold decisions always use original scalar values. */
function scheduleDraw(){if(frame)return;frame=requestAnimationFrame(()=>{frame=null;draw();});}
/** Allocate high-DPI canvas backing memory only when its display dimensions change. */
function context(canvas){const box=$('plot-wrap').getBoundingClientRect();const ratio=Math.min(2,window.devicePixelRatio||1);if(canvas.width!==Math.round(box.width*ratio)||canvas.height!==Math.round(box.height*ratio)){canvas.width=Math.round(box.width*ratio);canvas.height=Math.round(box.height*ratio);}const ctx=canvas.getContext('2d');ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,box.width,box.height);return{ctx,width:box.width,height:box.height};}
/** Compute a nondegenerate transformed axis extent while leaving zero-valued sides visible. */
function extent(values,metric,scale){if(!values.length)return[0,1];let low=Math.min(...values),high=Math.max(...values);if(metric.unit==='%'&&scale==='linear')return[0,100];const pad=(high-low||Math.max(1,Math.abs(high)*.1))*.05;return[low>=0?Math.max(0,low-pad):low-pad,high+pad];}

/** Draw all finite points, colour by enabled-rule union, and retain exact coordinates for picking. */
function draw(){
  const{ctx,width,height}=context($('plot'));if(!state.metrics.length)return;
  const xs=state.settings.scatter.x_scale,ys=state.settings.scatter.y_scale;
  const xm=state.metrics.find(m=>m.id===state.settings.scatter.x),ym=state.metrics.find(m=>m.id===state.settings.scatter.y);
  const valid=state.classified.filter(row=>Number.isFinite(row[xm.id])&&Number.isFinite(row[ym.id]));
  const values=valid.map(row=>({row,x:transform(row[xm.id],xs),y:transform(row[ym.id],ys)}));
  const domain=state.zoom||[extent(values.map(p=>p.x),xm,xs),extent(values.map(p=>p.y),ym,ys)];
  const g={left:79,right:20,top:20,bottom:66,width:Math.max(20,width-99),height:Math.max(20,height-86),domain};state.geometry=g;
  const x=value=>g.left+(value-domain[0][0])/(domain[0][1]-domain[0][0])*g.width;
  const y=value=>g.top+g.height-(value-domain[1][0])/(domain[1][1]-domain[1][0])*g.height;
  ctx.font='11px Segoe UI';ctx.strokeStyle='#e5ede7';ctx.fillStyle='#75877a';
  for(let i=0;i<=5;i++){const tx=domain[0][0]+i/5*(domain[0][1]-domain[0][0]),ty=domain[1][0]+i/5*(domain[1][1]-domain[1][0]);ctx.beginPath();ctx.moveTo(x(tx),g.top);ctx.lineTo(x(tx),g.top+g.height);ctx.moveTo(g.left,y(ty));ctx.lineTo(g.left+g.width,y(ty));ctx.stroke();ctx.textAlign=i===0?'left':i===5?'right':'center';ctx.fillText(format(inverse(tx,xs)),x(tx),g.top+g.height+22);ctx.textAlign='right';ctx.fillText(format(inverse(ty,ys)),g.left-9,y(ty)+4);}
  ctx.fillStyle='#365a46';ctx.textAlign='center';ctx.fillText(`${xm.label} (${xm.unit})`,g.left+g.width/2,height-10);ctx.save();ctx.translate(15,g.top+g.height/2);ctx.rotate(-Math.PI/2);ctx.fillText(`${ym.label} (${ym.unit})`,0,0);ctx.restore();
  state.points=values.map(p=>({...p,px:x(p.x),py:y(p.y)}));
  ctx.save();ctx.beginPath();ctx.rect(g.left,g.top,g.width,g.height);ctx.clip();
  for(const status of ['unknown','retained','excluded']){ctx.fillStyle=COLOURS[status];ctx.globalAlpha=.58;for(const p of state.points)if(p.row.classification.status===status){ctx.beginPath();ctx.arc(p.px,p.py,2.5,0,2*Math.PI);ctx.fill();}}
  ctx.globalAlpha=1;const selected=state.points.find(p=>p.row.key===state.selected);if(selected){ctx.strokeStyle='#163f32';ctx.lineWidth=2;ctx.beginPath();ctx.arc(selected.px,selected.py,6,0,2*Math.PI);ctx.stroke();}ctx.restore();
  $('plot-title').textContent=`${xm.label} vs ${ym.label}`;$('plot-count').textContent=`${format(valid.length,0)} plotted / ${format(state.rows.length,0)} sides`;drawOverlay();
}

/** Redraw just hover/drag feedback; keep the scatter's background canvas unchanged on pointer moves. */
function drawOverlay(){const{ctx}=context($('overlay'));const g=state.geometry;if(!g)return;if(state.drag?.current){const[a,b]=[state.drag.start,state.drag.current];ctx.fillStyle='#26745322';ctx.strokeStyle='#267453';ctx.fillRect(Math.min(a.x,b.x),Math.min(a.y,b.y),Math.abs(a.x-b.x),Math.abs(a.y-b.y));ctx.strokeRect(Math.min(a.x,b.x),Math.min(a.y,b.y),Math.abs(a.x-b.x),Math.abs(a.y-b.y));}if(state.hover){ctx.strokeStyle='#223e30';ctx.beginPath();ctx.arc(state.hover.px,state.hover.py,5,0,Math.PI*2);ctx.stroke();}}
/** Return pointer coordinates relative to this canvas, independently of page scrolling. */
function pointer(event){const rect=$('overlay').getBoundingClientRect();return{x:event.clientX-rect.left,y:event.clientY-rect.top};}
/** Map a canvas coordinate into transformed metric space for rectangular and wheel zoom. */
function unproject(p){const g=state.geometry;return[g.domain[0][0]+(p.x-g.left)/g.width*(g.domain[0][1]-g.domain[0][0]),g.domain[1][1]-(p.y-g.top)/g.height*(g.domain[1][1]-g.domain[1][0])];}
/** Inspect nearby overlapping points without changing their positions or injecting display jitter. */
function hover(event){const p=pointer(event),g=state.geometry;if(!g)return;if(state.drag){state.drag.current=p;drawOverlay();return;}let closest=null,distance=81;const overlaps=[];for(const dot of state.points){if(dot.px<g.left||dot.px>g.left+g.width||dot.py<g.top||dot.py>g.top+g.height)continue;const d=(dot.px-p.x)**2+(dot.py-p.y)**2;if(d<81)overlaps.push(dot);if(d<distance){closest=dot;distance=d;}}state.hover=closest;$('tooltip').hidden=!closest;if(closest){const row=closest.row;$('tooltip').innerHTML=`<strong>${escape(row.key)}</strong><br>${escape(row.classification.status)}<br>X: ${format(row[state.settings.scatter.x],3)}<br>Y: ${format(row[state.settings.scatter.y],3)}${row.classification.reasons.length?'<br>'+escape(row.classification.reasons.map(id=>RULES.find(r=>r[0]===id)[1]).join(', ')):''}${overlaps.length>1?'<br>'+format(overlaps.length,0)+' nearby points; use the side list to distinguish them.':''}`;$('tooltip').style.left=Math.max(0,Math.min(p.x+12,$('plot-wrap').clientWidth-270))+'px';$('tooltip').style.top=Math.max(0,p.y-80)+'px';}drawOverlay();}

/** Save only the current INI settings after an explicit user action. */
async function save(){try{const saved=await api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(state.settings)});state.saved=clone(saved);dirty();$('status').textContent='Settings saved to valid_games.ini';}catch(error){showError(error);}}
/** Reload persisted values without saving the current experiment. */
async function reload(){if(!state.settings)return;try{++state.sequence;clearTimeout(speedTimer);state.settings=await api('/api/settings');state.saved=clone(state.settings);state.zoom=null;renderRules();renderAxes();await loadData();}catch(error){showError(error);}}
/** Download the current classification and thresholds; no source datasets are modified. */
function exportCsv(){
  const fields=['game_id','side','classification','exclusion_reasons','unknown_rules',...state.metrics.map(m=>m.id),'entered_free','speed_threshold_dps','minimum_active_percent','minimum_travel_robot_deg','maximum_shortfall_s','minimum_free_play_s','enabled_rules'];
  const quote=value=>'"'+String(value??'').replaceAll('"','""')+'"';
  const lines=state.classified.map(row=>fields.map(key=>quote(key==='classification'?row.classification.status:key==='exclusion_reasons'?row.classification.reasons.join('|'):key==='unknown_rules'?row.classification.unknown.join('|'):key==='speed_threshold_dps'?state.settings.low_interval.speed_dps:key==='minimum_active_percent'?state.settings.low_interval.min_percent:key==='minimum_travel_robot_deg'?state.settings.low_travel.min_robot_deg:key==='maximum_shortfall_s'?state.settings.short_duration.shortfall_s:key==='minimum_free_play_s'?state.settings.not_free_play.min_free_play_s:key==='enabled_rules'?RULES.filter(([id])=>state.settings[id].enabled).map(([id])=>id).join('|'):row[key])).join(','));
  const url=URL.createObjectURL(new Blob([fields.join(',')+'\n'+lines.join('\n')],{type:'text/csv;charset=utf-8'}));const link=document.createElement('a');link.href=url;link.download='valid_side_games.csv';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}

/** Initialise controls and load the cached summary; no raw telemetry is transferred to this page. */
async function boot(){
  state.settings=await api('/api/settings');state.saved=clone(state.settings);renderRules();
  $('save').addEventListener('click',save);$('reload-settings').addEventListener('click',reload);$('export').addEventListener('click',exportCsv);$('search').addEventListener('input',renderResults);
  $('reset-zoom').addEventListener('click',()=>{state.zoom=null;scheduleDraw();});new ResizeObserver(scheduleDraw).observe($('plot-wrap'));
  const overlay=$('overlay');overlay.addEventListener('pointermove',hover);overlay.addEventListener('pointercancel',()=>{state.drag=null;drawOverlay();});overlay.addEventListener('pointerleave',()=>{if(!state.drag){state.hover=null;$('tooltip').hidden=true;drawOverlay();}});
  overlay.addEventListener('pointerdown',event=>{if(event.button!==0||!state.geometry)return;state.drag={start:pointer(event),current:null};overlay.setPointerCapture(event.pointerId);});
  overlay.addEventListener('pointerup',event=>{if(!state.drag)return;const a=state.drag.start,b=pointer(event);state.drag=null;if(Math.abs(a.x-b.x)>7&&Math.abs(a.y-b.y)>7){const p=unproject(a),q=unproject(b);state.zoom=[[Math.min(p[0],q[0]),Math.max(p[0],q[0])],[Math.min(p[1],q[1]),Math.max(p[1],q[1])]];scheduleDraw();}else if(state.hover)select(state.hover.row.key);drawOverlay();});
  overlay.addEventListener('dblclick',()=>{state.zoom=null;scheduleDraw();});overlay.addEventListener('wheel',event=>{if(!event.ctrlKey||!state.geometry)return;event.preventDefault();const anchor=unproject(pointer(event)),factor=Math.exp(Math.max(-1,Math.min(1,event.deltaY*.002)));state.zoom=state.geometry.domain.map((bounds,i)=>bounds.map(value=>anchor[i]+(value-anchor[i])*factor));scheduleDraw();},{passive:false});
  await loadData();
}
window.validGames={state,change,select,loadData,save,reload}; // Readable QA hook; classification logic remains the tested pure module.
boot().catch(showError);
