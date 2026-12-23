'use strict';
(() => {
  const labels = {median:'전체 순위', two:'결측 2자리', four:'결측 4자리', sample:'상위 8 + 무작위 2', rotate:'미검토 우선 교대'};
  function compare(data, lag, rate, limit) {
    if (!['2','7','14'].includes(lag) || !['5','20','40'].includes(rate) || !['10','12','14'].includes(limit)) {
      throw new RangeError('Unknown synthetic scenario');
    }
    const group = data.grid[lag][rate];
    const rows = ['median','two','four','sample'].map(key => {
      const p = group.policies[key], b = p.limits[limit];
      const delta = b.joint ? (b.delta > 0 ? '+' : '') + b.delta + '건 / ' + b.joint + '구간' : '비교 보류';
      return [labels[key], p.hits, p.gained, p.lost, b.over + ' / ' + data.windows, delta];
    });
    const s = group.policies.sample;
    const context = lag+'일 지연 · 결측 '+rate+'% · '+limit+'분 한도 ─ 위험 '+data.positives+'건 중 '+group.masked+
      '건에 결측이 있습니다. 같은 지연에서 결측이 없을 때는 '+group.complete+'건을 포착했습니다.';
    const audit = '각 구간의 상위 8건을 먼저 고르고 나머지 1,992건에서 2건씩 무작위로 뽑습니다. 50구간에서 이렇게 뽑은 총 100건 중 위험은 '+
      s.random_hits+'건이었습니다. 같은 합성 자료에서 구간마다 2건씩 뽑을 때 50구간 모두 무작위 점검에서 위험을 놓칠 확률은 약 '+
      (s.zero_ppm/10000).toFixed(2)+'%입니다. 무작위 표본에서 발견되지 않아도 나머지 행에 위험이 남을 수 있습니다.';
    return {rows,context,audit};
  }
  if (typeof module !== 'undefined' && module.exports) { module.exports = {compare}; return; }
  const $ = id => document.getElementById('joint-'+id);
  const data = JointData;
  function table(id, rows, bars) {
    $(id).replaceChildren(...rows.map(row => {
      const tr = document.createElement('tr');
      row.forEach((value,i) => {
        const cell = document.createElement(i ? 'td':'th');
        if (!i) cell.scope = 'row';
        if (i === 1 && bars) {
          const meter = document.createElement('meter');
          meter.max = data.positives; meter.value = value; meter.setAttribute('aria-hidden','true');
          cell.append(meter);
        }
        cell.append(String(value));
        if (value === '비교 보류') cell.className = 'joint-held';
        tr.append(cell);
      });
      return tr;
    }));
  }
  function render() {
    const view = compare(data,$('lag').value,$('rate').value,$('limit').value);
    $('context').textContent = view.context;
    table('rows',view.rows,true);
    $('limit-note').textContent = '포착 수는 시간 초과를 포함한 전체 50구간의 결과입니다. 마지막 열은 해당 방식과 전체 순위가 모두 한도를 지킨 구간에서만 비교합니다. 공통 구간이 없으면 비교를 보류합니다.';
    $('audit').textContent = view.audit;
  }
  for (const key of ['rate','lag','limit']) $(key).addEventListener('change',render);
  render();
  table('rounds',['median','two','rotate'].map(key => {
    const p = data.repeated[key];
    return [labels[key],p.unique,p.missed_occurrences+' / '+data.positives*3,p.missed_three+' / '+data.positives];
  }),false);
  const channel = {ranking:'순위 산출',audit:'대조'};
  const dispositions = {usable:'대조 가능',duplicate:'중복 수신',historical:'이전 개정본',
    malformed:'완료 여부 형식 오류',conflict:'같은 번호에 다른 결과',incomplete:'미완료',stale:'유효 기간 초과'};
  table('receipts',data.controls.receipts.map((r,i) => [
    i+1,r.step+1,channel[r.channel],channel[r.origin],r.count,dispositions[data.controls.reasons[i]]
  ]),false);
  const reasons = {'audit/absent':'대조 기록 없음',shared_origin:'동일 출처의 사본', 'audit/conflict':'같은 번호에 다른 결과',
                   'capture/overrun':'수집 시간 4초가 한도 3초를 초과',
                   'ranking/incomplete':'순위 산출 미완료','audit/stale':'대조 기록 유효 기간 초과'};
  const state = {hold:'보류', recheck:'정상 1회 · 재확인', clear:'정상 2회 연속 · 보류 해제'};
  data.controls.issues.forEach((issues,i) => {
    const li=document.createElement('li');
    li.textContent=[...issues.map(v=>reasons[v] || v),state[data.controls.recovery[i]]].join(' · ');
    $('checks').append(li);
  });
  if (data.controls.timing === 'wrong_time') {
    $('timing').textContent='3~5초에 필요한 경보가 1초에 도착했습니다. 4초의 다른 경보로는 이 조건을 충족할 수 없습니다.';
  }
  const reveal = () => {
    const item = location.hash === '#joint-review' ? $('review') :
      location.hash === '#missing-review' ? document.getElementById('missing-review') : null;
    if (item) item.open = true;
  };
  window.addEventListener('hashchange',reveal);
  reveal();
})();
