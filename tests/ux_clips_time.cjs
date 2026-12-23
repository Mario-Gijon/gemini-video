'use strict';
const assert = require('node:assert/strict');
const {sampleAt, build, filterRecords} = require('../gemini_video/web/clip_visuals.js');

const samples = [1, 2.7, 9].map(time => ({time}));
assert.equal(sampleAt(samples, .9, 0, 10), null);
assert.equal(sampleAt(samples, 1, 0, 10), samples[0]);
assert.equal(sampleAt(samples, 2.69, 0, 10), samples[0]);
assert.equal(sampleAt(samples, 4, 0, 10), samples[1]);
assert.equal(sampleAt(samples, 9, 0, 10), samples[2]);
assert.equal(sampleAt(samples, 9.01, 0, 10), null);
assert.equal(sampleAt(samples, 4, 3, 10), null);
assert.equal(sampleAt(samples, 5, 0, 5), null);
assert.equal(sampleAt([], 1, 0, 2), null);
assert.equal(sampleAt(samples, NaN, 0, 10), null);
assert.equal(sampleAt([samples[1]], 2.7, 0, 10), samples[1]);
assert.equal(sampleAt([samples[1]], 2.8, 0, 10), null);
const duplicates = [{time: 2}, {time: 2}, {time: 4}];
assert.equal(sampleAt(duplicates, 2, 0, 5), duplicates[1]);
const data = {coordinate_system:{scale:'unknown'}, teams:[], players:[],
  events:[{id:'event',time_s:2}], passes:[{id:'pass',event_id:'event',
    basis:'observed',start:{x:1,y:1},end:{x:2,y:2}}]};
const flags = {V04:true,V07:true};
const model = build(data, flags, 10);
assert.equal(model.data.V04.length, 0);
assert.equal(model.data.V07.length, 1);
assert.equal(filterRecords(model.data.V07,{from:3,to:5,team:'',player:'',playerTeams:new Map()},'V07').length,0);
console.log('Clips: tiempos irregulares, límites, duplicados y filtros OK');
