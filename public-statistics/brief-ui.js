'use strict';

const BriefView = (() => {
  const percent = p => p.share === null ? '—' : p.share.toFixed(1) + '%';
  const meter = value => `<span class="meter" aria-hidden="true"><i style="width:${value}%"></i></span>`;

  function populate() {
    const date = new Date(researchScores.generated_at).toLocaleDateString('ko-KR', {timeZone:'Asia/Seoul'});
    $('#briefDate').textContent = date + ' 산출 / ';
    $('#officeList').innerHTML = rankedOffices.map(row =>
      `<button type="button" data-office="${esc(row.office)}" data-top="${row.rank <= 4}" disabled>
        <span class="position">${String(row.rank).padStart(2,'0')}<span class="sr-only">순위</span></span>
        <b>${esc(row.office)}</b>${meter(row.score)}
        <span class="points">${row.score.toFixed(2)}점</span>
      </button>`).join('');
    $('#toggleRanks').disabled = false;
    $('#archiveTable').innerHTML = `<table>
      <caption>${esc(date)} 산출 · 항목별 가중 기여와 통합 점수 (점)</caption>
      <thead><tr>${['순위','지방청','감염병','인력','물자 (전국)','통합 점수','기존 분류'].map(t =>
        '<th scope="col">'+t+'</th>').join('')}</tr></thead>
      <tbody>${rankedOffices.map(row =>
        `<tr><td>${row.rank}</td><th scope="row">${esc(row.office)}</th>
        ${row.parts.map(part => '<td>'+part.points.toFixed(2)+'</td>').join('')}
        <td>${row.score.toFixed(2)}</td><td>${esc(row.grade)}</td></tr>`).join('')}</tbody></table>`;
  }

  function composition(row) {
    const biggest = row.parts.reduce((a,b) => a.points >= b.points ? a : b);
    const leaders = row.parts.filter(p => p.points === biggest.points).map(p => p.name);
    const each = leaders.length > 1 ? '각각 ' : '';
    const sentence = biggest.share === null ? '모든 항목이 0점이라 비중을 계산할 수 없습니다.' :
      `${leaders.join('·')} 지표가 통합 점수의 ${each}${percent(biggest)}를 차지합니다.`;
    const [health, staff] = row.parts;
    const end = health.share + staff.share;
    const background = health.share === null ? 'var(--track)' :
      `conic-gradient(var(--health) ${health.share}%,var(--staff) 0 ${end}%,var(--supply) 0)`;
    $('#scoreComposition').innerHTML = `
      <p class="finding">${sentence}</p>
      <div class="donut" style="background:${background}">
        <div>통합 점수<strong>${row.score.toFixed(2)}</strong></div>
      </div>
      <div class="parts">${row.parts.map(p =>
        `<div class="part ${p.kind}"><span>${p.name}${p.kind === 'supply' ? ' (전국)' : ''}</span>
        ${meter(p.share ?? 0)}<b>${percent(p)}</b></div>`).join('')}</div>`;
    $('#compositionNote').hidden = false;
  }

  function update() {
    const group = offices[selected];
    const related = Object.keys(offices).filter(region => offices[region].includes(selectedOffice));
    const row = rankedOffices.find(r => r.office === selectedOffice);
    ResearchMap.highlight(selected, related, selectedOffice, row?.rank);
    $('#briefTitle').textContent = selectedOffice+' 지방청 분석';
    $('#officeChoice').hidden = group.length < 2;
    const select = $('#briefOffice');
    if (select.dataset.region !== selected) {
      select.replaceChildren(...group.map(name => new Option(name, name)));
      select.dataset.region = selected;
    }
    select.value = selectedOffice;
    if (!row) return;
    for (const button of $('#officeList').children) {
      button.disabled = false;
      button.setAttribute('aria-pressed',String(button.dataset.office === selectedOffice));
    }
    composition(row);
  }

  function unavailable() {
    const explanation = '연구 결과를 불러오지 못했습니다. 순위와 비중은 표시하지 않습니다.';
    $('#officeList').replaceChildren();
    $('#toggleRanks').disabled = true;
    $('#briefDate').textContent = '';
    $('#compositionNote').hidden = true;
    $('#scoreComposition').textContent = explanation;
    $('#archiveTable').textContent = explanation;
  }

  function bind() {
    const toggle = $('#menuToggle');
    const menu = $('#navigation');
    function setOpen(open) {
      toggle.setAttribute('aria-expanded',String(open));
      menu.classList.toggle('open',open);
    }
    toggle.addEventListener('click', () => {
      setOpen(!menu.classList.contains('open'));
      if (menu.classList.contains('open')) menu.querySelector('a').focus();
    });
    menu.addEventListener('click',() => setOpen(false));
    document.addEventListener('keydown',event => {
      if (event.key === 'Escape' && menu.classList.contains('open')) {
        setOpen(false);
        toggle.focus();
      }
    });
    const expand = $('#toggleRanks');
    expand.addEventListener('click',() => {
      const all = $('#officeList').classList.toggle('expanded');
      expand.setAttribute('aria-expanded',String(all));
      expand.textContent = all ? '순위 접기 ↑' : '전체 '+rankedOffices.length+'개 권역 →';
    });
    $('#officeList').addEventListener('click',event => {
      const office = event.target.closest('button')?.dataset.office;
      if (!office) return;
      selectRegion(ResearchBrief.provinceFor(office,selected,offices),office);
      if (window.matchMedia('(max-width: 850px)').matches) {
        $('#briefTitle').focus({preventScroll:true});
        $('#brief').scrollIntoView({block:'start'});
      }
    });
    $('#briefOffice').addEventListener('change',event => selectRegion(selected,event.target.value));
    $('#briefReport').addEventListener('click',() => $('#prepareReport').click());
  }
  return {bind,populate,update,unavailable};
})();
