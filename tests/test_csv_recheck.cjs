const {test} = require('node:test');
const assert = require('node:assert/strict');
const recheck = require('../public-statistics/csv-recheck.js');
const {review,required} = require('../public-statistics/csv-review.js');
const {numeric,parseCSV,csv} = require('../public-statistics/statistics-tools.js');
const generic = {mode:'generic',id:'ID',column:'값'};
const make = rows => ({columns:['ID','값'],rows});
const run = (a,b,opts=generic) => recheck.compare(a,b,opts,review,numeric);

test('demo compares exactly the shared IDs without counting dropped errors as cleared',()=>{
  const {before,after,options} = recheck.example();
  const r = run(before,after,options);
  assert.deepEqual(r.counts,{cleared:2,remaining:2,newIssue:1,clean:1,removed:1,added:1});
  assert.deepEqual([r.common,r.beforeHeld,r.afterHeld,r.changed],[6,4,3,5]);
  assert.equal(r.rows.find(x=>x.state==='removed').prior.reasons.length,1);
  assert.deepEqual(recheck.allocate(r.pending,2),{
    limit:2,first:{records:[2,3],types:1},rotated:{records:[2,5],types:2}
  });
});

test('field and record order are irrelevant and zero-padded identifiers stay distinct',()=>{
  const a = make([['01','-1'],['1','0'],['11','']]);
  const b = {columns:['값',' ID '],rows:[['3','11'],['0','1'],['-1',' 01 ']]};
  const original = JSON.stringify([a,b]);
  const r = run(a,b);
  assert.equal(r.changed,1);
  assert.deepEqual(r.rows.map(x=>x.next.row),[4,3,2]);
  assert.equal(r.counts.cleared,1);
  assert.equal(JSON.stringify([a,b]),original);
});

test('block ambiguous IDs and schema mismatches instead of pairing by position',()=>{
  const ok=make([['A','0']]);
  for(const rows of [[[' ','1']],[['A','1'],[' A ','2']]]){
    assert.throws(()=>run(ok,make(rows)),/수정본/);
    assert.throws(()=>run(make(rows),ok),/원본/);
  }
  assert.throws(()=>run(ok,make([['B','1']])),/일치하는/);
  assert.throws(()=>run(ok,{columns:['ID',' 값 ','값'],rows:[['A','1','2']]}),/중복/);
  assert.throws(()=>run(ok,{...ok,columns:['ID','개수']}),/열 제목/);
  assert.throws(()=>run(ok,ok,{...generic,id:'값'}),/다르게/);
  assert.throws(()=>run(ok,ok,{...generic,id:'없는 열'}),/필요한 열/);
});

test('same error count can hide a new issue and a cleared issue',()=>{
  const r=run(make([['A','?'],['B','1']]),make([['A','0'],['B','']]));
  assert.equal(r.beforeHeld,r.afterHeld);
  assert.deepEqual(r.rows.map(x=>x.state),['cleared','newIssue']);
  assert.equal(r.changed,2);
});

test('changed reason stays held and added rows are separate but still eligible for review',()=>{
  const r=run(make([['A','']]),make([['B',''],['A','?']]));
  assert.equal(r.counts.remaining,1);
  assert.equal(r.counts.added,1);
  assert.notDeepEqual(r.rows[0].prior.reasons,r.rows[0].next.reasons);
  assert.equal(r.afterHeld,1);
  assert.equal(r.pending.length,2);
  assert.deepEqual(recheck.allocate(r.pending,50).rotated.records,[2,3]);
});

test('regional matching uses the entire identity and counts one row for multiple issues',()=>{
  const regional = rows => ({columns:required,rows});
  const a = regional([['서울','2025','3','명','s'],['경기','2025','1','명','s']]);
  const b = regional([['서울','2025','3','건','s'],['경기','2025','-1','명','s'],['예시','?','','건','s']]);
  const r=run(a,b,{mode:'regional'});
  assert.deepEqual([r.common,r.counts.added,r.counts.removed,r.counts.newIssue],[1,2,1,1]);
  assert.equal(r.pending.length,2);
  assert.equal(r.pending[1].next.reasons.length,3);
  assert.deepEqual(recheck.allocate(r.pending,4).rotated,{records:[3,4],types:4});
  assert.throws(()=>run(a,regional([...a.rows,a.rows[0]]),{mode:'regional'}),/중복/);
  assert.throws(()=>run(a,regional([['서울','2025','3','명','']]),{mode:'regional'}),/비어/);
});

test('round robin uses unique rows with exact equal budgets, including empty and capped sets',()=>{
  const rows=Array.from({length:23},(_,i)=>[String(i),i<20?'':'x']);
  const {pending}=run(make(rows),make(rows));
  for (const k of [1,2,5,23,50]){
    const {first,rotated,limit}=recheck.allocate(pending,k);
    assert.equal(limit,Math.min(k,23));
    for (const side of [first,rotated]){
      assert.equal(side.records.length,limit);
      assert.equal(new Set(side.records).size,limit);
    }
  }
  for(const bad of [0,-1,null,'2',1.5,51,NaN]) assert.throws(()=>recheck.allocate(pending,bad));
  assert.equal(recheck.allocate([],5).limit,0);
});

test('ledger safely exports formula-like text, line breaks and signed numbers',()=>{
  const a=make([['=A','+1+1'],['B','-9'],['C','"a\nb"']]);
  const b=make([['=A','3'],['B','+2'],['C','text']]);
  const rows=parseCSV(csv(recheck.exportRows(run(a,b)))).rows;
  assert.equal(rows[0][0],"'=A");
  assert.equal(rows[0][5],"'+1+1");
  assert.deepEqual(rows[1].slice(5,7),['-9','+2']);
  assert.equal(rows[2][5],'"a\nb"');
});

test('an ID header matching a report column still yields a readable ledger',()=>{
  const a={columns:['구분','값'],rows:[['A','0']]};
  const r=run(a,a,{...generic,id:'구분'});
  assert.deepEqual(parseCSV(csv(recheck.exportRows(r))).rows[0].slice(0,3),['A','값','양쪽 통과']);
});
