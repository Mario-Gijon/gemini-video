'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const clips = require('../gemini_video/web/clip_visuals.js');
const input = JSON.parse(fs.readFileSync(0,'utf8'));
const model = v=>clips.build(v.data,v.flags,12);
const rich=model(input.rich), partial=model(input.partial), sparse=model(input.sparse);
const keys=Object.keys(clips.names);
assert.equal(keys.length,19);
assert.ok(rich.data.V19.length);assert.ok(partial.data.V19.length);assert.equal(sparse.data.V19.length,0);
for(const key of keys.filter(k=>k!=='V19')) {
  assert.ok(rich.data[key].length, key+' rich');
  assert.ok(partial.data[key].length, key+' partial');
  assert.equal(model(input.cases[key]).data[key].length,0,key+' missing');
  assert.equal(!!sparse.data[key].length,['V07','V17'].includes(key),key+' sparse');
  const filter={team:'',player:'',from:0,to:12,playerTeams:new Map([['pa','ta'],['pb','ta'],['pc','tb']])};
  assert.equal(clips.filterRecords(rich.data[key],filter,key).length,rich.data[key].length);
  assert.equal(clips.filterRecords(rich.data[key],{...filter,from:11,to:12},key).length,0,key+' time');
  assert.equal(clips.filterRecords(rich.data[key],{...filter,team:'ta',player:'pc'},key).length,0,key+' incompatible');
}
const counts=rich.data.V12[0].counts;
assert.deepEqual(counts,[['ta',2],['tb',1]]);
assert.equal(rich.data.V13[0].snap.id,'snap1');
assert.equal(rich.data.V18[1].team,null);
assert.equal(rich.data.V10[0].r.destination,undefined);
assert.equal(rich.data.V15[0].basis,'interpreted');
assert.equal(rich.data.V14[0].basis,'hypothetical');
assert.equal(clips.filterRecords(rich.data.V05,{team:'tb',player:'',from:0,to:12,
  playerTeams:new Map([['pa','ta'],['pb','ta'],['pc','tb']])},'V05').length,1);
const geom=clips.pitchGeometry({system:'metres',length_m:105,width_m:68});
assert.equal(geom.xmax,105); assert.equal(geom.ymax,68);
assert.deepEqual(geom.point({x:0,y:0}),[geom.x,geom.y]);
assert.ok(Math.abs(geom.point({x:105,y:68})[0]-(geom.x+geom.w))<1e-8);
const filtered=clips.build(input.rich.data,input.rich.flags,12,{from:8,to:12});
assert.equal(filtered.data.V12.length,0);
assert.equal(filtered.data.V13.length,0);
assert.equal(filtered.data.V01.length,2);
console.log('18 rich, partial and missing-evidence models passed');
