/** Run with node --test tests/*.test.mjs from this folder. No dependencies or raw recording access. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { thresholdFlags, flagRanges, thresholdDuration, clampRange, contextTracks } from '../public/signal.mjs';

/** Compare finite floating-point results without mistaking expected missing support for zero. */
function close(actual, expected, tolerance = 1e-7) { assert.ok(Math.abs(actual - expected) <= tolerance, `${actual} != ${expected}`); }

test('thresholds use any axis, are strict, and retain unknown rather than zero', () => {
  const series = [[2, 2.01, null, 0, null], [0, 0, 0, 9, 9]]; // Equality, strict crossing, unknown, and known crossing despite a missing channel.
  assert.deepEqual([...thresholdFlags(series, 2)], [0, 1, -1, 1, 1]);
  assert.deepEqual(flagRanges(thresholdFlags(series, 2)), [[1, 2], [3, 5]]);
});

test('visible above-threshold fractions use actual partial-bin durations', () => {
  const measured = thresholdDuration(Int8Array.from([1, 0, 1]), 0, .1, [.05, .25]); // Only half of first/last bins visible.
  close(measured.above, .1); close(measured.valid, .2); close(measured.share, .5);
  const missing = thresholdDuration(Int8Array.from([-1, -1]), 0, .1, [0, .2]); // No known measurements.
  assert.equal(missing.share, null); close(missing.unknown, .2);
});

test('linked zoom ranges stay inside recording bounds and cannot collapse', () => {
  assert.deepEqual(clampRange([-10, 10], [0, 100]), [0, 20]);
  assert.deepEqual(clampRange([95, 115], [0, 100]), [80, 100]);
  const narrow = clampRange([10, 10.01], [0, 100]); close(narrow[1] - narrow[0], .2);
});

test('practice/free-play and run/pause are independent, preserve unknown gaps, and do not call tutorial free play', () => {
  const phases = [{ start: -10, end: 0, stage: 'tutorial', paused: false }, { start: 0, end: 3, stage: 'play', paused: false }, { start: 3, end: 5, stage: 'play', paused: true }, { start: 5, end: 10, stage: 'play', paused: false }]; // One global pause inside play.
  const practice = [{ start: 0, end: 1, player: 1 }, { start: 1, end: 3, player: 1 }, { start: 3, end: 4, player: 2 }, { start: 5, end: 10, player: 0 }]; // Missing controller observation between 4 and 5 seconds.
  const tracks = contextTracks(phases, practice);
  assert.deepEqual(tracks.stage, [{ start: -10, end: 0, value: 'tutorial' }, { start: 0, end: 10, value: 'play' }]);
  assert.deepEqual(tracks.running, [{ start: -10, end: 3, value: 'running' }, { start: 3, end: 5, value: 'paused' }, { start: 5, end: 10, value: 'running' }]);
  assert.deepEqual(tracks.practice, [{ start: -10, end: 0, value: 'tutorial' }, { start: 0, end: 3, value: 'p1' }, { start: 3, end: 4, value: 'p2' }, { start: 5, end: 10, value: 'free' }]);
  assert.equal(practice[0].end, 1); // Merging must not mutate copied input intervals.
});
