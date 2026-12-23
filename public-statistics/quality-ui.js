'use strict';
(() => {
  const q=QualityStudy, $=id=>document.getElementById(id);
  const text=(id,s)=>{$(id).textContent=s;};
  const fmt=n=>n==null?'—':typeof n==='number'?String(Number(n.toPrecision(15))):String(n);
  const labels={
    changed:'값 변경 / Changed', format:'표기만 변경 / Format', same:'동일 / Same',
    held:'보류 / Held', added:'추가 / Added', removed:'제외 / Removed',
    unit:'단위 / Unit', source:'출처 / Source', metric:'항목 / Metric', kind:'자료 종류 / Kind',
    definition:'정의 / Definition', metadata:'정보 미비 / Metadata', observation:'관측 시각 / Observation',
    rights:'사용 조건 / Permission', invalid:'비수치·범위 / Value', clock:'시각 오류 / Time',
    late:'미도착 / Late', badRepeat:'반복값 제외 / Repeat excluded',badReference:'기준값 제외 / Reference excluded',
    short:'기준 이후 행 부족 / Insufficient history or follow-up', series:'혼합 계열 또는 자료 종류 확인 / Incompatible series or role',
    order:'원본 시각 누락·중복·역순 / Missing or unordered timestamps', baseline:'기준 행 보류 / Ineligible baseline',
    delay:'기준 자료 수신 지연 / Baseline unavailable at first follow-up',
    flat:'기준 변동 부족 / Insufficient variation',unstable:'기준 구간 이탈 / Review baseline',
    computed:'계산 / Computed', noPairs:'비교 쌍 없음 / No pairs',base:'기준 / Baseline',
    unknown:'판정 보류 / Unknown',outside:'이탈 / Outside',inside:'범위 내 / Inside',
    notRun:'미실행 / Not run', stale:'버전·입력·결과 불일치 / Mismatch', incomplete:'기록 미비 / Incomplete',
    unverified:'근거 불일치 / Unverified', conflict:'선언 모순 / Conflict', staticOnly:'정적 검토 / Static only',
    declaredPass:'실행 성공 신고 / Reported pass',declaredFail:'실행 실패 신고 / Reported failure'
  };
  const words=keys=>keys.map(k=>labels[k]).join(' · ');
  const example=q.sample();
  let data, audit, receipts=[], page=0, demo=true, generation=0, verification=0, receiptVersion=0;
  const revision=ReleaseVersion.revision;
  const describe=r=>r.series?Object.values(r.series).join(' / '):labels.series;
  const metric=(name,value)=>[name,value];
  function table(id,rows) {
    const wrap=document.createElement('div'), t=document.createElement('table');
    wrap.className='scroll';
    wrap.tabIndex=0;
    const head=t.createTHead().insertRow(), body=t.createTBody();
    for (const title of rows[0]) {
      const th=document.createElement('th');
      th.scope='col';
      th.textContent=title;
      head.append(th);
    }
    for (const cells of rows.slice(1)) {
      const tr=body.insertRow();
      for(const cell of cells) tr.insertCell().textContent=fmt(cell);
    }
    wrap.append(t);
    $(id).replaceChildren(wrap);
  }

  function plot(c) {
    const frame=$('plot');
    frame.replaceChildren();
    text('plotNote','');
    if(c.status!=='computed') {text('chartInfo',labels.held+' · '+labels[c.status]);return;}
    text('chartInfo','LCL '+fmt(c.lower)+'   /   CL '+fmt(c.center)+'   /   UCL '+fmt(c.upper)+
      '   ·   이탈 수와 판정 수 · Outside / screened '+c.outside+' / '+c.screened+'   ·   보류 / unknown '+(c.points.length-c.n-c.screened));
    text('plotNote','회색은 기준 구간, 주황색은 이탈, 빈 구간은 보류입니다. Grey baseline · orange signals · gaps withheld.');
    const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
    svg.setAttribute('viewBox','0 0 940 244');
    svg.setAttribute('role','img');
    svg.setAttribute('aria-label',$('chartInfo').textContent);
    function draw(tag,attrs,content) {
      const node=document.createElementNS(ns,tag);
      for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
      if(content!=null)node.textContent=content;
      svg.append(node);
      return node;
    }
    const values=c.points.filter(p=>p.value!==null).map(p=>p.value);
    const min=Math.min(c.lower,...values),max=Math.max(c.upper,...values);
    const x=i=>22+755*i/(c.points.length-1), y=v=>204-174*(v-min)/(max-min);
    draw('rect',{x:10,y:10,width:x(c.n-0.5)-10,height:205,fill:'#edf2f5'});
    for(const [name,v] of [['UCL',c.upper],['CL',c.center],['LCL',c.lower]]) {
      draw('line',{x1:10,x2:790,y1:y(v),y2:y(v),stroke:'#7e99a3','stroke-dasharray':'5 4'});
      draw('text',{x:800,y:y(v)+4},name+' '+Number(v.toPrecision(6)));
    }
    let previous=null;
    c.points.forEach((p,i)=>{
      if(p.value===null){previous=null;return;}
      const color=p.state==='outside'?'#bb4d0b':p.state==='base'?'#55697a':'#00756e';
      if(previous && i!==c.n)draw('line',{x1:x(i-1),x2:x(i),y1:y(previous.value),y2:y(p.value),stroke:color,'stroke-width':1.8});
      const point=draw('circle',{cx:x(i),cy:y(p.value),r:p.state==='outside'?5:Math.max(1.5,Math.min(4,220/c.points.length)),fill:color});
      const title=document.createElementNS(ns,'title');
      title.textContent=p.id+' · '+fmt(p.value)+' · '+labels[p.state];
      point.append(title); previous=p;
    });
    draw('text',{x:14,y:235},'1');
    draw('text',{x:765,y:235},String(c.points.length));
    frame.append(svg);
  }

  function tables(r,a) {
    const c=r.chart, m=r.agreement;
    const summary=[['항목 / Item','결과 / Result'],['자료 / Series',describe(r)],['기준 시각 / As of',r.asOf],
      ['비교 가능 / Comparable',r.usable],...Object.entries(r.counts).map(([k,v])=>[labels[k],v]),
      ['관리도 / Chart',labels[c.status]],['기준 행 / Baseline',c.n],['LCL',c.lower],['CL',c.center],['UCL',c.upper],
      ['이탈 / Outside',c.outside],['이후 판정 / Screened',c.screened],['측정 비교 / Agreement',labels[m.status]],
      ['범위 / Scope','형식과 측정값 검토 · No prediction or certification']];
    const profiles=[['자료 / File','전체 / Rows','개별 적격 / Eligible',...Object.keys(r.left.issues).map(k=>labels[k])],
      ...[r.left,r.right].map((f,i)=>[i?'수정본 / Revision':'원본 / Original',f.rows,f.admitted,...Object.values(f.issues)])];
    const pairs=[['측정 비교 / Comparison','짝 / Pairs','평균 절대차 / MAE','평균 차이 / Bias'],
      ['전체 · 반복값 − 측정값 / All repeats',m.count,m.mae,m.bias],
      ['전체 · 측정값 − 기준값 / All references',m.refCount,m.refMae,m.refBias]];
    const f=r.followUp;
    if(f) pairs.push(['후속 · 반복값 − 측정값 / Follow-up repeats',f.count,f.mae,f.bias],
      ['후속 · 측정값 − 기준값 / Follow-up references',f.refCount,f.refMae,f.refBias]);
    const auditRows=[['식별 / Evidence','SHA-256 또는 버전 / Version or digest'],
      ['버전 / Commit',a.revision],['원본 / Original',a.inputs[0]],['수정본 / Revision',a.inputs[1]],['결과 / Result',a.result]];
    const ledger=[['ID','상태 / State','원본 / Before','수정 / After','차이 / Delta','반복 / Repeat','기준 / Reference',
      '보류·참고 / Reasons','원본 사유 / Original','수정본 사유 / Revision'],
      ...r.rows.map(x=>[x.id,labels[x.state],x.before,x.after,x.delta,x.repeat,x.reference,words([...x.reasons,...x.notes]),words(x.leftIssues),words(x.rightIssues)])];
    const chart=[['ID','측정 / Value','구간 / Status'],...c.points.map(p=>[p.id,p.value,labels[p.state]])];
    return {'요약 Summary':summary,'적격성 Intake':profiles,'행별 Ledger':ledger,'관리도 SPC':chart,
      '일치도 Pairs':pairs,'감사 Audit':auditRows,'검토 Reviews':reviewTable()};
  }
  function reviewTable() {
    const rows=[['검토자 / Reviewer','구분 / Mode','결과 / Status','명령 / Command','종료 / Exit','증빙 / SHA-256']];
    for(const r of receipts) rows.push([r.reviewer,r.mode,labels[r.status],r.command,r.exit,r.hash]);
    if(!receipts.length) rows.push(['등록 없음 / None submitted','','','','','']);
    return rows;
  }
  function renderLedger() {
    const rows=tables(data,audit)['행별 Ledger'];
    const filter=$('filter').value;
    const chosen=rows.slice(1).filter((r,i)=>filter==='all'||data.rows[i].state===filter);
    table('ledger',[rows[0],...chosen.slice(page*20,page*20+20)]);
    $('prev').disabled=!page;
    $('next').disabled=(page+1)*20>=chosen.length;
    text('scope','선택 '+chosen.length+'행 중 '+(chosen.length?page*20+1:0)+'–'+Math.min(chosen.length,(page+1)*20)+
      '행 · 인쇄는 현재 표, Excel은 전체 행입니다. Print shows this page. Excel includes all rows.');
  }
  function render() {
    const r=data, t=tables(r,audit);
    text('tag',demo?'가상 예제 · SYNTHETIC EXAMPLE':'사용자 자료 · LOCAL FILES');
    text('context',describe(r)+' · 기준 시각 / As of '+r.asOf+' · 기준 / Baseline '+r.n+
      ' · 추가 / Added '+r.counts.added+' · 제외 / Removed '+r.counts.removed);
    $('cards').replaceChildren();
    for(const [label,count] of [metric('비교 가능 / Comparable',r.usable),metric(labels.changed,r.counts.changed),
      metric('공통행 보류 / Held',r.counts.held),metric(labels.format,r.counts.format)]) {
      const tile=document.createElement('div'),span=document.createElement('span'),b=document.createElement('b');
      span.textContent=label;b.textContent=count;tile.append(span,b);$('cards').append(tile);
    }
    table('profiles',t['적격성 Intake']);
    table('agreement',t['일치도 Pairs']);
    if(r.agreement.status!=='computed') $('agreement').append(labels[r.agreement.status]);
    table('audit',t['감사 Audit']);
    table('reviews',reviewTable());
    plot(r.chart);
    renderLedger();
    $('report').hidden=false;
  }

  function invalidate() {
    generation++;verification++;receiptVersion++;
    $('report').hidden=true;
    data=null; audit=null; receipts=[]; page=0;
    for (const id of ['prior','receipt','evidence']) $(id).value='';
    $('filter').value='all';
    for (const id of ['cards','profiles','agreement','ledger','audit','reviews','plot','tag','context',
      'plotNote','chartInfo','scope','error','reviewNote','match','status']) text(id,'');
    text('mode',demo?'가상 자료 · Demo':'로컬 자료 · Local');
  }
  async function read(file,extension,limit=5*1024*1024) {
    if (!file || !file.name.toLowerCase().endsWith(extension) || file.size>limit)
      throw Error('파일 형식과 크기를 확인하세요. Check file type and size.');
    return file.arrayBuffer();
  }
  const decode=buffer=>new TextDecoder('utf-8',{fatal:true}).decode(buffer);
  async function run() {
    invalidate();
    const id=generation, when=$('cutoff').value.trim(), n=$('n').valueAsNumber;
    try {
      const bytes=demo?[example.original,example.revision].map(s=>new TextEncoder().encode(s)):
        await Promise.all(['before','after'].map(name=>read($(name).files[0],'.csv')));
      if (id!==generation) return;
      const result=q.run(decode(bytes[0]),decode(bytes[1]),when,n);
      const record=await q.audit(result,revision,await Promise.all(bytes.map(q.hash)));
      if (id!==generation) return;
      data=result; audit=record;
      render();
      text('status',result.usable?'검토 완료 · Review complete':'비교 가능한 공통 행 없음 · No comparable records');
    } catch(e) {if(id===generation){invalidate();text('error',e.message);}}
  }
  function download(content,name) {
    const url=URL.createObjectURL(content), link=document.createElement('a');
    link.href=url; link.download='triguard-'+name;link.click();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
  }
  function saveJSON(obj,name) {
    download(new Blob([JSON.stringify(obj,null,2)],{type:'application/json'}),name+'.json');
  }
  function loadDemo() {
    demo=true;
    $('before').value='';$('after').value='';
    $('cutoff').value=example.asOf;$('n').value=example.n;
    run();
  }
  for (const name of ['before','after']) $(name).onchange=()=>{demo=false;invalidate();};
  for (const name of ['cutoff','n']) $(name).oninput=invalidate;
  $('clear').onclick=()=>{
    demo=false;$('before').value='';$('after').value='';$('cutoff').value='';$('n').value='10';invalidate();
  };
  $('demo').onclick=loadDemo;
  $('run').onclick=run;
  $('templateA').onclick=()=>download(new Blob([example.original],{type:'text/csv'}),'original.csv');
  $('templateB').onclick=()=>download(new Blob([example.revision],{type:'text/csv'}),'revision.csv');
  $('excel').onclick=()=>download(QualityWorkbook.build(tables(data,audit)),'quality.xlsx');
  $('pdf').onclick=()=>window.print();
  $('json').onclick=()=>saveJSON(audit,'audit');
  for (const k of ['changed','format','same','held','added','removed']) $('filter').add(new Option(labels[k],k));
  $('filter').onchange=()=>{page=0;renderLedger();};
  $('next').onclick=()=>{page++;renderLedger();};
  $('prev').onclick=()=>{page--;renderLedger();};
  $('prior').onchange=async()=>{
    const id=++verification;
    text('match','');
    try {
      const prior=JSON.parse(decode(await read($('prior').files[0],'.json',32768)));
      if (id===verification) text('match',q.replay(audit,prior)?'입력·설정·결과 일치 / Exact replay':'불일치 / Mismatch');
    } catch(e){if(id===verification)text('match','대조 실패 / Cannot verify');}
  };
  $('receiptTemplate').onclick=()=>saveJSON({reviewer:'',mode:'not_run',audit,digest:'',command:'',exit:null},'receipt');
  for (const name of ['receipt','evidence']) $(name).onchange=()=>{receiptVersion++;text('reviewNote','');};
  $('addReview').onclick=async()=>{
    const id=++receiptVersion;
    try {
      const evidence=$('evidence').files[0];
      const item=JSON.parse(decode(await read($('receipt').files[0],'.json',32768)));
      if (id!==receiptVersion) return;
      if (receipts.length>=50) throw Error('최대 50건 / Maximum 50 reviews');
      if (receipts.some(r=>r.reviewer===String(item.reviewer).trim())) throw Error('검토자 중복 / Duplicate reviewer');
      if (evidence && (!evidence.size || evidence.size>5*1024*1024)) throw Error('근거 파일은 1바이트~5MB / Evidence size 1 B–5 MB');
      const hash=evidence?await q.hash(await evidence.arrayBuffer()):null;
      if (id!==receiptVersion) return;
      const status=q.receipt(item,hash,audit);
      text('reviewNote',labels[status]);
      if (['incomplete','conflict','stale','unverified'].includes(status)) return;
      receipts.push({reviewer:item.reviewer.trim(),mode:item.mode,command:item.command,exit:item.exit,status,hash});
      table('reviews',reviewTable());
      $('receipt').value='';$('evidence').value='';
    } catch(e){if(id===receiptVersion)text('reviewNote',e.message);}
  };
  loadDemo();
})();
