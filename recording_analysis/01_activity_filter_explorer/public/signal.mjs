/** Pure signal math shared by the browser worker and Node tests. No libraries or source-file access. */

/** Classify each sample using all six axes: 1 certainly above, 0 certainly below/equal, -1 unknown.
 * A known crossing counts even when another channel is missing; no known crossing plus a missing channel is unknown.
 */
export function thresholdFlags(series, threshold) {
  const count = series[0]?.length || 0; // Common uniform support length.
  const flags = new Int8Array(count); // 1/0/-1 states, separate from plotted colours.
  for (let index = 0; index < count; index++) {
    let above = false; // At least one finite channel exceeds the strict threshold.
    let complete = true; // All channels must be finite to establish a non-crossing sample.
    for (const channel of series) {
      const value = channel[index]; // Actual full-resolution value, not a downsampled rendering point.
      if (value === null || !Number.isFinite(value)) complete = false;
      else if (value > threshold) above = true;
    }
    flags[index] = above ? 1 : complete ? 0 : -1;
  }
  return flags;
}

/** Convert consecutive threshold-state samples into half-open index ranges; charts shade only 1-ranges. */
export function flagRanges(flags, wanted = 1) {
  const ranges = []; // Pairs of start and exclusive end indices, retaining brief crossings.
  let start = -1; // Current matching run, or -1 when outside one.
  for (let index = 0; index <= flags.length; index++) {
    if (index < flags.length && flags[index] === wanted) { if (start < 0) start = index; }
    else if (start >= 0) { ranges.push([start, index]); start = -1; }
  }
  return ranges;
}

/** Measure above/valid/unknown duration in a visible time window, weighting partial edge intervals correctly. */
export function thresholdDuration(flags, start, dt, range) {
  let above = 0; // Seconds certainly above threshold.
  let valid = 0; // Seconds with known above/below classification.
  let unknown = 0; // Seconds not classifiable from available axes.
  const first = Math.max(0, Math.floor((range[0] - start) / dt)); // First possibly overlapping interval.
  const last = Math.min(flags.length, Math.ceil((range[1] - start) / dt)); // Exclusive final candidate interval.
  for (let index = first; index < last; index++) {
    const duration = Math.max(0, Math.min(range[1], start + (index + 1) * dt) - Math.max(range[0], start + index * dt)); // Actual overlap, not a rounded bin count.
    if (flags[index] < 0) unknown += duration;
    else { valid += duration; if (flags[index] === 1) above += duration; }
  }
  return { above, valid, unknown, share: valid > 0 ? above / valid : null };
}

/** Clamp a shared zoom range inside the recording while retaining a minimum useful 0.2 s width. */
export function clampRange(range, bounds) {
  const full = bounds[1] - bounds[0]; // Maximum available wall-clock span.
  const width = Math.min(full, Math.max(.2, range[1] - range[0])); // Do not permit degenerate drag zooms.
  const left = Math.min(bounds[1] - width, Math.max(bounds[0], range[0])); // Keep the whole range inside data bounds.
  return [left, left + width];
}

/** Merge adjacent identical context intervals, keeping gaps and transitions explicit; used by the timeline bars. */
export function mergeIntervals(intervals) {
  const output = []; // Compact copies; source export objects must not be modified.
  for (const item of [...intervals].sort((a, b) => a.start - b.start)) {
    if (!(item.end > item.start)) continue;
    const previous = output[output.length - 1]; // Last known label, separated from any gap.
    if (previous && previous.value === item.value && Math.abs(previous.end - item.start) < 1e-7) previous.end = item.end;
    else output.push({ ...item });
  }
  return output;
}

/** Produce independent shared-stage, side-specific practice and pause/run tracks without inferring free play from gaps. */
export function contextTracks(phases, practice = []) {
  const stage = mergeIntervals(phases.map(phase => ({ start: phase.start, end: phase.end, value: phase.stage }))); // Stage alone, not duplicated whenever paused changes.
  const running = mergeIntervals(phases.map(phase => ({ start: phase.start, end: phase.end, value: phase.paused ? 'paused' : 'running' }))); // Running/paused remains independent of practice progression.
  const observed = practice.filter(item => Number.isInteger(item.player) && item.player >= 0 && item.player <= 6)
    .map(item => ({ start: item.start, end: item.end, value: item.player === 0 ? 'free' : `p${item.player}` })); // Native code 0 is meaningful only in exported play intervals.
  const outsidePlay = phases.filter(phase => phase.stage !== 'play').map(phase => ({ start: phase.start, end: phase.end, value: phase.stage })); // Tutorial/reset never become free play.
  return { stage, practice: mergeIntervals([...outsidePlay, ...observed]), running };
}
