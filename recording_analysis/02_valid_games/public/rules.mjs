/** Pure exclusion logic shared by the browser and Node tests. No telemetry or settings writes occur here. */
export const RULES = [
  ['not_free_play','Never entered free play'],
  ['short_duration','Short duration'],
  ['low_travel','Low dial travel'],
  ['low_interval','Low active-input share'],
];

/** Compare a known metric; null is unknown, never a numeric zero. */
function compare(value, predicate) { return Number.isFinite(value) ? predicate(value) : null; }

/** Evaluate all four rules; any enabled failure excludes, otherwise enabled unknowns remain unresolved. */
export function evaluate(row, settings) {
  let free = null;
  if (row.entered_free === false) free = true;
  if (row.entered_free === true) free = settings.not_free_play.min_free_play_s === 0 ? false : compare(row.free_play_s,v=>v<settings.not_free_play.min_free_play_s);
  const hits = {
    not_free_play: free,
    short_duration: compare(row.duration_shortfall_s,v=>v>settings.short_duration.shortfall_s),
    low_travel: compare(row.total_dial_travel_deg,v=>v<settings.low_travel.min_robot_deg),
    low_interval: compare(row.active_share_pct,v=>v<settings.low_interval.min_percent),
  };
  const reasons = RULES.filter(([id])=>settings[id].enabled&&hits[id]===true).map(([id])=>id);
  const unknown = RULES.filter(([id])=>settings[id].enabled&&hits[id]===null).map(([id])=>id);
  return { status: reasons.length ? 'excluded' : unknown.length ? 'unknown' : 'retained', reasons, unknown, hits };
}

/** Summarize union exclusions and per-rule overlap without double-counting any side. */
export function classify(rows,settings) {
  const counts={retained:0,excluded:0,unknown:0};
  const matches=Object.fromEntries(RULES.map(([id])=>[id,0]));
  const unique=Object.fromEntries(RULES.map(([id])=>[id,0]));
  const classified=rows.map(row=>{const result=evaluate(row,settings);counts[result.status]++;for(const[id]of RULES)if(result.hits[id]===true)matches[id]++;if(result.reasons.length===1)unique[result.reasons[0]]++;return {...row,classification:result};});
  return {rows:classified,counts,matches,unique};
}
