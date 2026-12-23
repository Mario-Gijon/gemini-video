const assert = require('node:assert/strict');
const {sampleAt, interpolate, passNetwork, build, filterRecords} = require('../gemini_video/web/clip_visuals.js');

const samples = [{time: 1}, {time: 2.7}, {time: 9}];
assert.equal(sampleAt(samples, .9, 0, 10), null);
assert.equal(sampleAt(samples, 4, 0, 10), samples[1]);
assert.equal(sampleAt(samples, 9, 0, 10), samples[2]);
assert.equal(sampleAt(samples, 9.01, 0, 10), null);
assert.equal(sampleAt(samples, 4, 3, 10), null);
assert.equal(sampleAt([], 1, 0, 10), null);
assert.equal(sampleAt(samples, NaN, 0, 10), null);

const a = {time_s: 2, basis: 'observed', team_id: 'a', evidence_ids: ['e'], playerIds: ['p']};
const b = {...a, time_s: 2.4};
const ctx = {cameraConfirmed: true, coord: {system: 'pitch_percent', scale: 'known', length_m: 100, width_m: 60},
  evidence: [{id: 'e', start_s: 1, end_s: 3}], possessions: [{team_id: 'a', basis: 'observed', start_s: 1, end_s: 3}],
  aPoint: {x: 10, y: 20}, bPoint: {x: 14, y: 20}};
const near = p => { assert.ok(Math.abs(p.x-12)<1e-9); assert.equal(p.y,20); };
near(interpolate(a, b, 2.2, ctx));
for (const [left, right, t, context] of [
  [a,b,1.9,ctx], [a,b,2.4,ctx], [a,b,2.2,{...ctx,cameraConfirmed:false}],
  [a,{...b,basis:'interpreted'},2.2,ctx], [a,{...b,team_id:'b'},2.2,ctx],
  [a,{...b,evidence_ids:[]},2.2,ctx], [a,b,2.2,{...ctx,evidence:[]}],
  [a,b,2.2,{...ctx,possessions:[{team_id:'a',basis:'observed',start_s:1,end_s:2.1}]}],
  [a,b,2.2,{...ctx,coord:{system:'metres',scale:'unknown'}}],
  [a,{...b,time_s:5.1},2.2,{...ctx,evidence:[{id:'e',start_s:1,end_s:6}],possessions:[{team_id:'a',basis:'observed',start_s:1,end_s:6}]}], [a,b,2.2,{...ctx,bPoint:{x:99,y:20}}],
  [a,{...b,playerIds:[]},2.2,{...ctx,player:true,playerId:'p'}]
]) assert.equal(interpolate(left,right,t,context), null);
near(interpolate(a,b,2.2,{...ctx,player:true,playerId:'p'}));
near(interpolate({...a,basis:'estimated'},{...b,basis:'estimated'},2.2,{...ctx,coord:{system:'pitch_percent',scale:'unknown'}}));
const longer={...b,basis:'estimated',time_s:4.5};
const relative={...ctx,coord:{system:'pitch_percent',scale:'unknown'},evidence:[{id:'e',start_s:1,end_s:5}],possessions:[{team_id:'a',basis:'observed',start_s:1,end_s:5}]};
near(interpolate({...a,basis:'estimated'},longer,3.25,relative));
assert.equal(interpolate({...a,basis:'estimated'},longer,3.25,{...relative,bPoint:{x:100,y:100}}), null);

const pass = (ids, basis='observed') => ({ids, team:'a', basis});
const passes = [pass(['p','q']),pass(['q','r']),pass(['p','q'])];
const pos = (id,x) => ({player_id:id,point:{x,y:20}});
const snap = t => ({time_s:t,basis:'observed',players:[pos('p',10+t),pos('q',20+t),pos('r',30+t)]});
const d = {player_snapshots:[snap(1),snap(3)]};
assert.deepEqual(passNetwork(passes,d).get('p'),{x:12,y:20});
assert.equal(passNetwork(passes.slice(0,2),d),null);
assert.equal(passNetwork(passes,{player_snapshots:[snap(1),snap(1)]}),null);
assert.equal(passNetwork(passes,d,{from:2,to:4}),null);
assert.equal(passNetwork(passes.map(p=>({...p,basis:'estimated'})),d),null);
const list=[{time:1,end:3,team:'a',ids:['p']},{time:5,team:'b',ids:['q']}];
assert.deepEqual(filterRecords(list,{from:2,to:4,team:'',player:'',playerTeams:new Map()},'V11'),[list[0]]);
console.log('Clips motion: irregular time, bounds, estimates, identity, evidence, possession, speed, network and filters PASS');
