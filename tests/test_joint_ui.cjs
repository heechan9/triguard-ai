'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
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
  assert.deepEqual(data.controls.recovery,['hold','hold','hold','hold','hold','recheck','clear']);
});
test('joint information remains separate from uploaded files', () => {
  const html=read('quality.html'),source=read('joint-ui.js');
  const joint = html.indexOf('id="joint-review"'), setup = html.indexOf('id="setup"');
  assert.ok(joint >= 0 && setup >= 0 && joint < setup);
  for (const id of ['lag','rate','limit','context','rows','rounds','receipts','checks','timing','audit','limit-note']) {
    assert.equal(html.split('id="joint-'+id+'"').length,2);
  }
  assert.doesNotMatch(source,/fetch\(|XMLHttpRequest|\.files\b|localStorage|innerHTML/);
});

// Build the DOM test double from the page's actual ids and option defaults.
test('browser entry renders, listens to all three selectors and explains receipts', () => {
  class Element extends EventTarget {
    children = [];
    textContent = '';
    replaceChildren(...nodes) { this.children = [...nodes]; }
    append(...nodes) { this.children.push(...nodes); }
    setAttribute(key, value) { this[key] = value; }
  }
  const html = read('quality.html');
  const elements = new Map(Array.from(html.matchAll(/ id="([^"]+)"/g), m => [m[1], new Element()]));
  for (const [,id,options] of html.matchAll(/<select id="(joint-[^"]+)">([\s\S]*?)<\/select>/g)) {
    elements.get(id).value = options.match(/<option value="(\d+)" selected>/)[1];
  }
  const window = new EventTarget(), location = {hash:'#joint-review'};
  const document = {getElementById:id => elements.get(id),createElement:() => new Element()};
  const context = vm.createContext({document,window,location});
  const scripts = Array.from(html.matchAll(/<script src="(joint-[^"]+\.js)"><\/script>/g), m => m[1]);
  assert.deepEqual(scripts,['joint-data.js','joint-ui.js']);
  for (const name of scripts) vm.runInContext(read(name),context,{filename:name});
  const el = key => elements.get('joint-'+key);
  function select(key,value) {
    el(key).value = value;
    el(key).dispatchEvent(new Event('change'));
  }
  const cell = (key,r,c) => el(key).children[r].children[c].children.at(-1);
  assert.equal(el('review').open,true);
  assert.match(el('context').textContent,/7일.*20%.*12분/);
  assert.match(el('audit').textContent,/구간마다 2건씩.*50구간.*98\.70%/);
  assert.equal(cell('rows',2,5),'비교 보류');
  assert.equal(cell('rounds',1,3),'2 / 64');
  assert.equal(el('receipts').children.length,17);
  assert.equal(el('checks').children.length,7);
  assert.match(el('checks').children.at(-1).textContent,/보류 해제/);
  for (const [r,reason] of [[1,'중복 수신'],[2,'이전 개정본'],[3,'완료 여부 형식 오류'],
                            [7,'같은 번호에 다른 결과'],[11,'미완료'],[12,'유효 기간 초과']]) {
    assert.equal(cell('receipts',r,5),reason);
  }
  select('limit','14');
  assert.equal(cell('rows',2,5),'+8건 / 50구간');
  select('lag','2');
  assert.equal(cell('rows',1,1),'57');
  select('rate','5');
  assert.equal(cell('rows',1,1),'60');
  assert.equal(cell('rows',1,3),'2');
  assert.equal(el('rows').children.length,4);
  assert.match(el('context').textContent,/2일.*5%.*14분/);
  location.hash = '#missing-review';
  window.dispatchEvent(new Event('hashchange'));
  assert.equal(elements.get('missing-review').open,true);
});
