'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const {compare} = require('../public-statistics/joint-ui.js');
const read = file => fs.readFileSync(path.join(__dirname,'../public-statistics',file),'utf8');
const data = JSON.parse(read('joint-data.js').split(' = ')[1].trim().slice(0,-1));

test('all 27 synthetic settings keep raw hits apart from paired feasible deltas', () => {
  for (const lag of ['2','7','14']) for (const rate of ['5','20','40']) for (const budget of ['10','12','14']) {
    const {rows,context} = compare(data,lag,rate,budget);
    assert.equal(rows.length,4);
    assert.ok(context.includes(lag+'일') && context.includes(rate+'%') && context.includes(budget+'분'));
    for (const [,hits,gained,lost,over,delta] of rows) {
      assert.equal(hits-rows[0][1],gained-lost);
      assert.ok(hits<=data.positives);
      if (over==='50 / 50') assert.equal(delta,'비교 보류');
    }
  }
});
test('joint demo count, warning and denominator labels', () => {
  const {rows,audit} = compare(data,'7','20','12');
  assert.deepEqual(rows.map(r=>r[1]),[51,55,59,51]);
  assert.deepEqual(rows[2].slice(4),['50 / 50','비교 보류']);
  assert.equal(compare(data,'7','20','14').rows[2][5],'+8건 / 50구간');
  assert.match(audit,/98\.70%/);
  assert.throws(()=>compare(data,'7','0','12'),RangeError);
  assert.deepEqual([data.repeated.two.missed_three,data.repeated.median.missed_three],[2,1]);
  assert.deepEqual(data.controls.recovery,['hold','hold','hold','hold','recheck','clear']);
});
test('joint information remains separate from uploaded files', () => {
  const html=read('quality.html'),source=read('joint-ui.js');
  assert.ok(html.indexOf('id="joint-review"') < html.indexOf('id="setup"'));
  for (const id of ['lag','rate','limit','context','rows','rounds','checks','timing','audit','limit-note']) {
    assert.equal(html.split('id="joint-'+id+'"').length,2);
  }
  assert.doesNotMatch(source,/fetch\(|XMLHttpRequest|\.files\b|localStorage|innerHTML/);
});
