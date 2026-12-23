'use strict';
// Snapshot quality checks only. This page never imports or updates stored research results.
const QualityStudy = (() => {
  const csv = typeof module === 'object' ? require('./statistics-tools.js') : StatisticsTools;
  const fields = ['id','metric','unit','definition','source','kind','use','observed_at','available_at','value','repeat','reference'];
  const identity = ['metric','unit','definition','source','kind'];
  const kinds = ['observed','estimated','reference','synthetic'];
  const revisionRE = /^[a-f0-9]{40}$/;
  const fail = message => { throw Error(message); };
  // Accepted decimals have <=15 significant digits, <=9 decimal places and magnitude <=1e12.
  // Use their round-tripping decimal form (expand small exponents) for exact comparisons.
  function scaled(value) {
    const [integer,fraction='']=(Math.abs(value)<1e-6?value.toFixed(9):String(value)).split('.');
    return BigInt(integer+fraction.padEnd(9,'0'));
  }
  const abs = v => v<0n?-v:v;
  const sum = list => list.reduce((s,v)=>s+v,0n);
  const mean = list => list.length ? Number(sum(list))/(1e9*list.length) : null;

  // Exact calendar date, clock and offset. Reject Date.parse rollover and unknown offsets.
  function instant(text) {
    const m = /^([1-9]\d{3}-\d\d-\d\d)T([01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,3})?(Z|[+-](?:(?:0\d|1[0-3]):[0-5]\d|14:00))$/.exec(text);
    if (!m || m[3] === '-00:00') return null;
    const day = Date.parse(m[1]+'T00:00:00Z');
    if (!Number.isFinite(day) || new Date(day).toISOString().slice(0,10)!==m[1]) return null;
    const time = Date.parse(text);
    return Number.isFinite(time) ? time : null;
  }

  // The template is deliberately narrow. Avoid accepting silently rounded identifiers or measurements.
  function measurement(raw) {
    if (!/^[+-]?\d+(?:\.\d{1,9})?$/.test(raw)) return null;
    const n = Number(raw);
    const digits = raw.replace(/^[+-]/,'').replace('.','').replace(/^0+/,'').replace(/0+$/,'');
    return Number.isFinite(n) && Math.abs(n)<=1e12 && digits.length<=15 ? n : null;
  }

  function parse(text) {
    const {columns,rows} = csv.parseCSV(text);
    if (columns.length!==fields.length || fields.some(f=>!columns.includes(f))) fail('양식 열을 확인하세요. Check template headers.');
    if (rows.length>5000) fail('파일별 최대 5,000행입니다. Maximum 5,000 rows per file.');
    const ids = new Set();
    return rows.map((cells,i) => {
      if (cells.some(v=>v.length>160 || /[\u0000-\u001f\u007f]/.test(v))) fail('셀 길이 또는 제어문자 오류. Invalid cell at record '+(i+2));
      const row = Object.fromEntries(columns.map((f,j)=>[f,cells[j].trim()]));
      if (!row.id || ids.has(row.id)) fail('식별값 누락 또는 중복. Missing or duplicate ID at record '+(i+2));
      ids.add(row.id);
      return row;
    });
  }

  function qualify(r, cutoff) {
    const reasons = [];
    const seen = instant(r.observed_at), ready = instant(r.available_at);
    if (identity.some(k=>!r[k]) || !kinds.includes(r.kind)) reasons.push('metadata');
    if (r.use!=='permitted') reasons.push('rights');
    if (seen===null || ready===null || ready<seen) reasons.push('clock');
    else if (ready>cutoff) reasons.push('late');
    const value = measurement(r.value);
    if (value===null) reasons.push('invalid');
    const repeat = measurement(r.repeat), ref = measurement(r.reference);
    const notes = [];
    if (r.repeat && repeat===null) notes.push('badRepeat');
    if (r.reference && ref===null) notes.push('badReference');
    return {row:r,seen,ready,reasons,notes,value,repeat,ref};
  }

  function compare(left, right) {
    const a = new Map(left.map(r=>[r.row.id,r])), b = new Map(right.map(r=>[r.row.id,r]));
    return Array.from(new Set([...a.keys(),...b.keys()]), id=>{
      const l=a.get(id), r=b.get(id);
      const reasons=[...new Set([...(l?.reasons||[]),...(r?.reasons||[])])];
      const notes=[...new Set([...(l?.notes||[]),...(r?.notes||[])])];
      if (l && r) {
        for (const f of identity) if (l.row[f]!==r.row[f]) reasons.push(f);
        if (l.seen!==r.seen) reasons.push('observation');
      }
      const state=!l?'added':!r?'removed':reasons.length?'held':
        l.value!==r.value?'changed':l.row.value!==r.row.value?'format':'same';
      const ok=['changed','format','same'].includes(state);
      return {id,state,reasons,notes,before:ok?l.value:null,after:ok?r.value:null,
        delta:ok?Number(scaled(r.value)-scaled(l.value))/1e9:null, repeat:ok?r.repeat:null, reference:ok?r.ref:null,
        seen:ok?r.seen:null, ready:ok?r.ready:null,
        leftIssues:l?.reasons||[],rightIssues:r?.reasons||[]};
    });
  }

  function chart(left, ledger, n, compatibleSeries) {
    const hold = why => ({status:why,n,points:[]});
    if (left.length<=n) return hold('short');
    if (!compatibleSeries || !['observed','synthetic'].includes(left[0].row.kind)) return hold('series');
    if (left.some((r,i)=>r.seen===null || (i && r.seen<=left[i-1].seen))) return hold('order');
    const base=left.slice(0,n);
    if (base.some(r=>r.reasons.length)) return hold('baseline');
    if (base.some(r=>r.ready>left[n].seen)) return hold('delay');
    const values=base.map(r=>scaled(r.value)),total=sum(values),count=BigInt(n);
    const ranges=values.slice(1).map((v,i)=>abs(v-values[i]));
    if (!sum(ranges)) return hold('flat');
    // Cross-multiply |v - mean| > 3 * mean moving range / 1.128.
    // Round only for display. Values exactly on either limit are inside.
    const factor=(count-1n)*1128n, span=3000n*sum(ranges)*count;
    const outside = v => abs(v*count-total)*factor>span;
    if (values.some(outside)) return hold('unstable');
    const limit = offset => Number(total*factor+offset)/(1e9*Number(count*factor));
    const lower=limit(-span),upper=limit(span),center=mean(values),mr=mean(ranges);
    if (!(lower<center && center<upper)) return hold('flat');
    const byId=new Map(ledger.map(r=>[r.id,r.after]));
    // The left file fixes both baseline and chronological slots, including missing follow-ups.
    const points=left.map((r,i)=>{
      const value=i<n?r.value:byId.get(r.row.id)??null;
      return {id:r.row.id,value,state:i<n?'base':value===null?'unknown':outside(scaled(value))?'outside':'inside'};
    });
    return {status:'computed',n,lower,center,upper,mr,points,
      screened:points.filter(p=>['inside','outside'].includes(p.state)).length,
      outside:points.filter(p=>p.state==='outside').length};
  }

  function agreement(rows,compatibleSeries,kind) {
    const empty={count:0,mae:null,bias:null,refCount:0,refMae:null,refBias:null};
    if (!compatibleSeries || !['observed','synthetic'].includes(kind)) return {...empty,status:'series'};
    const pairs=rows.filter(r=>r.repeat!==null).map(r=>scaled(r.repeat)-scaled(r.after));
    const refs=rows.filter(r=>r.reference!==null).map(r=>scaled(r.after)-scaled(r.reference));
    return {status:pairs.length || refs.length?'computed':'noPairs',
      count:pairs.length,mae:mean(pairs.map(abs)),bias:mean(pairs),
      refCount:refs.length,refMae:mean(refs.map(abs)),refBias:mean(refs)};
  }

  function run(original,revision,asOf,n) {
    const cutoff=instant(asOf);
    if (cutoff===null) fail('기준 시각에 날짜와 시간대를 지정하세요. Include a date and time zone.');
    if (!Number.isInteger(n) || n<10 || n>5000) fail('기준 구간은 10~5,000행입니다. Select 10–5,000 baseline rows.');
    const left=parse(original).map(r=>qualify(r,cutoff)), right=parse(revision).map(r=>qualify(r,cutoff));
    const rows=compare(left,right);
    const first=left[0].row;
    const homogeneous=left.every(r=>identity.every(f=>r.row[f]===first[f]));
    const counts={held:0,changed:0,format:0,same:0,added:0,removed:0};
    for (const row of rows) counts[row.state]++;
    const usable=counts.changed+counts.same+counts.format;
    const profile = items => ({
      rows:items.length, admitted:items.filter(r=>!r.reasons.length).length,
      issues:Object.fromEntries(['metadata','rights','clock','late','invalid'].map(k=>
        [k,items.filter(r=>r.reasons.includes(k)).length]))
    });
    const control=chart(left,rows,n,homogeneous);
    const screened=new Set(control.points.filter(p=>['inside','outside'].includes(p.state)).map(p=>p.id));
    return {asOf,n,rows,counts,usable,left:profile(left),right:profile(right),
      series:homogeneous?Object.fromEntries(identity.map(f=>[f,first[f]])):null,
      chart:control, agreement:agreement(rows,homogeneous,first.kind),
      followUp:control.status==='computed'?agreement(rows.filter(r=>screened.has(r.id)),homogeneous,first.kind):null};
  }

  function sample() {
    const values=[100,101,99,102,100,101,99,100,98,100,100,101,98,99,102,100,100,100];
    const original=values.map((v,i)=>{
      const day='2026-01-'+String(i+1).padStart(2,'0');
      return ['S'+String(i+1).padStart(2,'0'),'mass','g','v1','demo','synthetic','permitted',
        day+'T08:00:00Z',day+'T09:00:00Z',String(v),String(v+0.2),'100'];
    });
    const revised=original.map(row=>row.slice());
    revised[10][9]='100.0';
    revised[11][9]='110'; revised[11][10]='110.1';
    revised[12][2]='kg';
    revised[13][8]='2026-02-01T00:00:00Z';
    revised[14][6]='review';
    revised[15][9]=''; revised[15][10]='';
    revised[16][9]='91'; revised[16][10]='90.9';
    revised[17][0]='S19';
    const encode=rows=>csv.csv([fields,...rows]);
    return {original:encode(original),revision:encode(revised),asOf:'2026-01-31T00:00:00Z',n:10};
  }

  async function hash(input) {
    const bytes=typeof input==='string'?new TextEncoder().encode(input):input;
    return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),v=>v.toString(16).padStart(2,'0')).join('');
  }
  async function audit(result,revision,inputs) {
    if (!revisionRE.test(revision) || inputs.length!==2 || inputs.some(s=>!/^[a-f0-9]{64}$/.test(s))) fail('입력 식별 오류. Invalid audit inputs.');
    return {schema:'triguard-quality-v1',revision,inputs,asOf:result.asOf,n:result.n,
      result:await hash(JSON.stringify(result))};
  }
  function replay(current,saved) {
    return !!saved && Object.keys(current).length===Object.keys(saved).length &&
      Object.keys(current).every(k=>JSON.stringify(current[k])===JSON.stringify(saved[k]));
  }
  function receipt(item, evidenceDigest, auditRecord) {
    if (!item || !['static','executed','not_run'].includes(item.mode) ||
        typeof item.reviewer!=='string' || !item.reviewer.trim() || item.reviewer.length>80 ||
        (item.command!=null && (typeof item.command!=='string' || item.command.length>240)))
      fail('검토자와 방식을 확인하세요. Check reviewer and mode.');
    if (!item.audit || !replay(auditRecord,item.audit)) return 'stale';
    if (item.mode==='not_run') return item.command || item.exit!=null || item.digest || evidenceDigest ? 'conflict' : 'notRun';
    if (!evidenceDigest || evidenceDigest!==item.digest || !/^[a-f0-9]{64}$/.test(evidenceDigest)) return 'unverified';
    if (item.mode==='static') return item.command || item.exit!=null ? 'conflict' : 'staticOnly';
    if (!item.command?.trim() || !Number.isInteger(item.exit)) return 'incomplete';
    return item.exit===0?'declaredPass':'declaredFail';
  }
  return {fields,instant,measurement,run,sample,hash,audit,replay,receipt};
})();
if(typeof module!=='undefined')module.exports=QualityStudy;
