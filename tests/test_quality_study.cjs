'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const q = require('../public-statistics/quality-core.js');
const {parseCSV} = require('../public-statistics/statistics-tools.js');
const xlsx = require('../public-statistics/quality-xlsx.js');
const {original:a,revision:b,asOf:t,n} = q.sample();
const run = (x=a,y=b,time=t,k=n) => q.run(x,y,time,k);
const near = (x,y) => assert.ok(Math.abs(x-y)<1e-10, x+' vs '+y);

function edit(text,change) {
  const {columns,rows}=parseCSV(text);
  change(rows);
  return [columns,...rows].map(row=>row.map(v=>'"'+v.replaceAll('"','""')+'"').join(',')).join('\n');
}
const put=(text,row,key,value)=>edit(text,rows=>{rows[row][q.fields.indexOf(key)]=value;});

test('two snapshots keep additions and removals separate from the matched denominator',()=>{
  const r=run();
  assert.deepEqual(r.counts,{held:4,changed:2,format:1,same:10,added:1,removed:1});
  assert.deepEqual([r.left.rows,r.right.rows,r.right.admitted,r.usable],[18,18,15,13]);
  assert.deepEqual(r.rows.slice(12,16).map(x=>x.reasons),[['unit'],['late'],['rights'],['invalid']]);
  assert.deepEqual(r.rows.slice(12,16).map(x=>x.delta),[null,null,null,null]);
  assert.deepEqual(run(a,edit(b,rows=>rows.reverse())),r);
});

test('exact metadata and observation time alignment, no unit coercion',()=>{
  for(const k of ['unit','metric','source','definition','kind','observed_at']) {
    const value=k==='kind'?'observed':k==='observed_at'?'2026-01-01T08:01:00Z':'other';
    const r=run(a,put(b,0,k,value)).rows[0];
    assert.equal(r.state,'held');
    assert.ok(r.reasons.includes(k==='observed_at'?'observation':k));
  }
  assert.equal(run(a,put(b,0,'observed_at','2026-01-01T17:00:00+09:00')).rows[0].state,'same');
});

test('strict times, cutoff inclusive and no future values in statistics',()=>{
  for(const s of ['2026-02-29T00:00:00Z','2026-06-01T24:00:00Z','2026-01-01','2026-01-01T00:00:00-00:00','2026-01-01T12:00:00+14:01'])
    assert.throws(()=>run(a,b,s));
  assert.equal(q.instant('2024-02-29T09:00:00+09:00'),Date.UTC(2024,1,29));
  assert.equal(run(a,put(b,13,'available_at',t)).usable,14);
  assert.equal(run(a,put(b,13,'available_at','2026-01-31T00:00:00.001Z')).usable,13);
  assert.deepEqual(run(a,put(b,13,'value','999999')),run());
  assert.deepEqual(run(a,put(b,13,'available_at','2026-01-13T10:00:00Z')).rows[13].reasons,['clock']);
});

test('schema, uniqueness, size, numeric and baseline limits',()=>{
  for(const bad of [a.replace('"id"','"other"'),a.replace('S01','S02'),put(a,0,'id',' '),
    put(a,0,'source','x'.repeat(161)),edit(a,rows=>{while(rows.length<=5000) rows.push(rows[0]);})])
    assert.throws(()=>run(bad));
  for(const k of [9,10.5,5001,NaN]) assert.throws(()=>run(a,b,t,k));
  for(const v of ['1e5','1.1234567890','Infinity','0x10','','1000000000001','999999999999.1234'])
    assert.equal(q.measurement(v),null);
  assert.equal(q.measurement('-0.000000001'),-1e-9);
  assert.equal(q.measurement('000.00'),0);
});

test('fixed baseline, no replacement of missing slots and no baseline refitting',()=>{
  const c=run().chart;
  assert.equal(c.status,'computed');
  near(c.center,100);near(c.mr,16/9);near(c.lower,95.27186761229315);near(c.upper,104.72813238770685);
  assert.deepEqual([c.screened,c.outside],[3,2]);
  assert.deepEqual(c.points.filter(p=>p.state==='outside').map(p=>p.id),['S12','S17']);
  assert.equal(c.points.filter(p=>p.state==='unknown').length,5);
  assert.deepEqual(run(a,put(b,0,'value','999')).chart,c);
  assert.equal(run(a,put(b,11,'value','10000')).chart.upper,c.upper);
});

test('withhold chart on insufficient, delayed, mixed or unstable baseline data',()=>{
  assert.equal(run(edit(a,rows=>rows.splice(7))).chart.status,'short');
  assert.equal(run(put(a,5,'unit','kg')).chart.status,'series');
  assert.equal(run(put(a,0,'use','review')).chart.status,'baseline');
  assert.equal(run(put(a,0,'available_at','2026-01-11T08:00:01Z')).chart.status,'delay');
  assert.equal(run(put(a,0,'observed_at','2026-01-02T08:00:00Z')).chart.status,'order');
  assert.equal(run(edit(a,rows=>rows.forEach(r=>r[9]='100'))).chart.status,'flat');
  assert.equal(run(put(a,0,'value','1000')).chart.status,'unstable');
  const estimated=run(a.replaceAll('synthetic','estimated'),b.replaceAll('synthetic','estimated'));
  assert.deepEqual([estimated.usable,estimated.chart.status,estimated.agreement.status],[13,'series','series']);
});

test('paired repeat and reference errors have distinct denominators and signs',()=>{
  const m=run().agreement;
  assert.deepEqual([m.count,m.refCount],[13,13]);
  near(m.mae,2.4/13);near(m.bias,2.2/13);near(m.refMae,27/13);near(m.refBias,1/13);
  const r=run(a,put(put(put(b,0,'repeat',''),1,'repeat','bad'),2,'reference','bad'));
  assert.deepEqual([r.agreement.count,r.agreement.refCount,r.usable],[11,12,13]);
  assert.deepEqual(r.rows[1].notes,['badRepeat']);assert.deepEqual(r.rows[2].notes,['badReference']);
  assert.equal(run(a,edit(b,rows=>rows.forEach(r=>{r[10]=r[11]='';}))).agreement.status,'noPairs');
});

const makeAudit=async(x=a,y=b)=>q.audit(run(x,y),'a'.repeat(40),await Promise.all([x,y].map(q.hash)));
test('audit replay binds input bytes, ordering, settings, build and result',async()=>{
  const record=await makeAudit();
  assert.ok(q.replay(record,JSON.parse(JSON.stringify(record))));
  const withoutBOM=await makeAudit(a.slice(1));
  assert.equal(withoutBOM.result,record.result);
  for(const change of [withoutBOM,{n:11},{extra:true},{revision:'b'.repeat(40)},{asOf:''},
    {inputs:[...record.inputs].reverse()},{result:'0'.repeat(64)}])
    assert.equal(q.replay(record,{...record,...change}),false);
});

test('static, not-run, failed and declared passes cannot impersonate each other',async()=>{
  const audit=await makeAudit(),digest=await q.hash('sample evidence');
  const item={reviewer:'Reader',mode:'static',audit,digest};
  const check=change=>q.receipt({...item,...change},digest,audit);
  assert.equal(check({}),'staticOnly');
  assert.equal(check({exit:0}),'conflict');
  assert.equal(check({mode:'executed',exit:0}),'incomplete');
  assert.equal(check({mode:'executed',exit:'0',command:'test'}),'incomplete');
  assert.equal(check({mode:'executed',exit:0,command:'test'}),'declaredPass');
  assert.equal(check({mode:'executed',exit:1,command:'test'}),'declaredFail');
  assert.equal(check({mode:'not_run'}),'conflict');
  assert.equal(q.receipt({...item,mode:'not_run',digest:''},null,audit),'notRun');
  assert.equal(check({digest:'a'.repeat(64)}),'unverified');
  assert.equal(check({audit:{...audit,n:11}}),'stale');
  assert.throws(()=>check({reviewer:' '}));
});

test('spreadsheet exports numeric values and treats user strings as literal text',async()=>{
  const file=xlsx.build({Report:[['ID','Value'],['=2+3',3.5],['<x>&',null]]});
  const data=await file.text();
  assert.equal(data.slice(0,2),'PK');
  assert.match(data,/inlineStr/);assert.match(data,/&lt;x&gt;&amp;/);
  assert.match(data,/<v>3\.5<\/v>/);assert.match(data,/=2\+3/);
  assert.doesNotMatch(data,/<f[ >]|externalLink|vbaProject/);
});

test('both snapshots reject duplicate or missing IDs after trimming',()=>{
  for(const id of [' S01 ','']) {
    assert.throws(()=>run(put(a,17,'id',id)),/duplicate ID/);
    assert.throws(()=>run(a,put(b,17,'id',id)),/duplicate ID/);
  }
});

test('exact limits are inside and one decimal increment beyond either limit signals',()=>{
  const input=edit(a,rows=>{
    rows.splice(14);
    rows.slice(0,10).forEach((row,i)=>row[9]=i%2?'50001.128':'50000');
    ['49997.564','50003.564','49997.563999999','50003.564000001'].forEach((v,i)=>rows[10+i][9]=v);
  });
  const c=run(input,input).chart;
  assert.deepEqual(c.points.slice(10).map(p=>p.state),['inside','inside','outside','outside']);
  const small=edit(a,rows=>rows.forEach((r,i)=>{r[9]=i%2?'-0.000000001':'0';r[10]='0';}));
  assert.equal(run(small,small).agreement.mae,5e-10);
});

test('all valid pairs and screened follow-ups have separate denominators',()=>{
  const r=run(),f=r.followUp;
  assert.deepEqual([r.agreement.count,r.agreement.refCount,f.count,f.refCount],[13,13,3,3]);
  near(f.mae,0.4/3);near(f.refBias,1/3);
  assert.equal(run(put(a,0,'use','review')).followUp,null);
  const fewer=run(a,put(b,11,'repeat','')).followUp;
  assert.deepEqual([fewer.count,fewer.refCount],[2,3]);
});
