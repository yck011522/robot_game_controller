/** Run from this folder: node --test tests/rules.test.mjs. No corpus or external libraries are needed. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {evaluate,classify} from '../public/rules.mjs';

/** Return fresh independent rule settings so each test can modify one boundary explicitly. */
function settings(){return {not_free_play:{enabled:false,min_free_play_s:0},short_duration:{enabled:false,shortfall_s:5},low_travel:{enabled:false,min_robot_deg:100},low_interval:{enabled:false,speed_dps:3,min_percent:10}};}
const good={entered_free:true,free_play_s:100,duration_shortfall_s:5,total_dial_travel_deg:100,active_share_pct:10}; // Exact threshold equality passes all four rules.

test('disabled rules pass even when data is missing',()=>{assert.equal(evaluate({},settings()).status,'retained');});
test('strict duration boundary and inclusive safe travel/activity boundary',()=>{
  const s=settings();s.short_duration.enabled=s.low_travel.enabled=s.low_interval.enabled=true;
  assert.equal(evaluate(good,s).status,'retained');
  assert.deepEqual(evaluate({...good,duration_shortfall_s:5.01},s).reasons,['short_duration']);
  assert.deepEqual(evaluate({...good,total_dial_travel_deg:99.9,active_share_pct:9.9},s).reasons,['low_travel','low_interval']);
});
test('missing data stays unknown unless another enabled rule already excludes',()=>{
  const s=settings();s.low_travel.enabled=s.low_interval.enabled=true;
  assert.equal(evaluate({...good,total_dial_travel_deg:null},s).status,'unknown');
  assert.equal(evaluate({...good,total_dial_travel_deg:null,active_share_pct:0},s).status,'excluded');
});
test('free-play entry and optional observed duration are distinct',()=>{
  const s=settings();s.not_free_play.enabled=true;
  assert.equal(evaluate({...good,entered_free:false},s).status,'excluded');
  assert.equal(evaluate({...good,entered_free:null},s).status,'unknown');
  assert.equal(evaluate({...good,free_play_s:0},s).status,'retained');
  s.not_free_play.min_free_play_s=1;
  assert.equal(evaluate({...good,free_play_s:0},s).status,'excluded');
});
test('union counts do not double count overlapping rules',()=>{
  const s=settings();s.short_duration.enabled=s.low_travel.enabled=true;
  const result=classify([good,{...good,duration_shortfall_s:6,total_dial_travel_deg:0},{...good,total_dial_travel_deg:0}],s);
  assert.deepEqual(result.counts,{retained:1,excluded:2,unknown:0});
  assert.equal(result.matches.low_travel,2);assert.equal(result.unique.low_travel,1);assert.equal(result.unique.short_duration,0);
});
