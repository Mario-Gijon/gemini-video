'use strict';
const assert=require('node:assert/strict');
const {reconstruction,trackAt,defaultMode,aggregate}=require('../gemini_video/web/clip_visuals.js');
const p=(x,y)=>({x,y}), b=(id,t,x,team)=>({id,time_s:t,point:p(x,20),basis:'observed',team_id:team});
const d={coordinate_system:{system:'pitch_percent',scale:'unknown'},ball_positions:[b('b1',1,10,'a'),b('b2',11,30,'b')],
 player_snapshots:[{id:'s',time_s:2,basis:'observed',players:[{player_id:'p',point:p(10,10)},{player_id:'q',point:p(20,20)}]},
 {id:'z',time_s:12,basis:'observed',players:[{player_id:'p',point:p(30,10)}]}],
 events:[{id:'e',time_s:4}],passes:[{id:'pass',event_id:'e',basis:'observed',outcome:'successful',start:p(5,5),end:p(50,50)}]};
const tracks=reconstruction(d);
// Compatible endpoints support an approximate interpretive bridge.
assert.deepEqual(trackAt(tracks.get(''),6).point,p(20,20));
assert.equal(trackAt(tracks.get(''),0),null);
assert.equal(trackAt(tracks.get(''),12).kind,'reference');
assert.equal(trackAt(tracks.get('p'),7).kind,'interpolated');
const short=reconstruction({...d,ball_positions:[b('b1',1,10,'a'),b('b2',3,20,'a')]});
assert.deepEqual(trackAt(short.get(''),2).point,p(15,20));
assert.equal(trackAt(tracks.get('q'),7).kind,'reference');
assert.equal(tracks.get('').nodes.length,2);
const conflict=reconstruction({...d,ball_positions:[b('a',1,10),b('b',2,20),b('c',2,70),b('d',3,30)]});
assert.equal(conflict.get('').segments.length,0);
const fast=reconstruction({...d,ball_positions:[b('a',1,0),b('b',1.01,100)]});
assert.equal(trackAt(fast.get(''),1.005).kind,'reference');
assert.equal(defaultMode('V19'),'approximate');
assert.equal(aggregate('V02',false,'static'),true);
assert.equal(aggregate('V02',false,'animated'),false);
if(!process.stdin.isTTY && process.argv.includes('--real')){
 let input='';process.stdin.setEncoding('utf8');process.stdin.on('data',s=>input+=s);
 process.stdin.on('end',()=>{
 const real=JSON.parse(input), ts=reconstruction(real);
 const players=[...ts].filter(([id])=>id!=='');
 const count=players.filter(([,t])=>t.segments.length).length;
 console.log(JSON.stringify({ballPositions:(real.ball_positions||[]).length,snapshots:(real.player_snapshots||[]).length,
  playersWithCompatibleEndpoints:count,playersWithPositions:players.length,ballSegments:ts.get('')?.segments.length||0,
  passWithoutFlightTime:(real.passes||[]).filter(p=>{const e=real.events.find(e=>e.id===p.event_id);return !(e?.end_s>e?.time_s)}).length}));
 });
}else console.log('Reconstruction unit tests passed');
