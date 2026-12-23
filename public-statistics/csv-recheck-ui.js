'use strict';

function setupRecheck(readFile) {
  const file = $('#pairFile'), key = $('#pairKey'), budget = $('#pairBudget');
  const link = $('#pairDownload'), error = $('#pairError');
  let input = null, options, comparison, generation = 0;

  function reset(clearFile = true) {
    generation++;
    comparison = null;
    if (clearFile) file.value = '';
    if (!budget.validity.valid || !budget.value) budget.value = '2';
    error.textContent = '';
    $('#pairResult').hidden = true;
    for (const name of ['Title','Metrics','Evidence','Scope','Plan','Table']) $('#pair'+name).replaceChildren();
    if (link.getAttribute('href')?.startsWith('blob:')) URL.revokeObjectURL(link.href);
    link.removeAttribute('href');
    link.hidden = true;
  }

  function configure(data, mode, index) {
    reset();
    input = data;
    key.replaceChildren();
    file.disabled = true;
    $('#pairFields').hidden = !input;
    if (!input) {
      $('#pairBase').textContent = '위에서 원본 CSV를 먼저 불러오거나 가상 예제를 선택하세요.';
      return;
    }
    const regional = mode === 'regional';
    const column = regional ? '값' : data.columns[index].trim();
    options = {mode, column};
    $('#pairKeyLabel').hidden = regional;
    $('#pairBase').textContent = '원본 ' + data.name + ' · 검사 열 ' + column + '. ' +
      (regional ? '지역·연도·단위·출처로 맞춥니다. 이 중 하나가 바뀌면 별도 행으로 표시합니다.' :
        '행마다 다르고 수정 전후에 그대로인 식별 열을 고르세요.') +
      ' 두 파일의 열 제목과 인코딩은 같아야 합니다.';
    if (!regional) {
      key.add(new Option('식별 열 선택',''));
      data.columns.forEach((name,i) => {
        if (i !== index) key.add(new Option(name, name.trim()));
      });
      if (key.options.length < 2) error.textContent = '수치 열 외에 식별 열이 하나 더 필요합니다.';
    }
    file.disabled = !regional;
  }

  function plan() {
    if (!comparison) return;
    const area = $('#pairPlan');
    try {
      const {limit,first,rotated} = CSVRecheck.allocate(comparison.pending, budget.valueAsNumber);
      area.textContent = '보완 대상 ' + comparison.pending.length + '행 중 ' + limit + '행 확인\n' +
        '파일 순서 · ' + first.types + '종류 · 기록 ' + first.records.join(', ') + '번\n' +
        '사유별 순환 · ' + rotated.types + '종류 · 기록 ' + rotated.records.join(', ') + '번';
    } catch (e) { area.textContent = e.message; }
  }

  function show(before, after, settings, example) {
    const result = CSVRecheck.compare(before, after, settings, CSVReview.review, StatisticsTools.numeric);
    const {counts, common, changed, beforeHeld, afterHeld, pending} = result;
    $('#pairTitle').textContent = example ? '가상 예제 · 두 파일 비교' : before.name + ' → ' + after.name;
    const metrics = $('#pairMetrics');
    for (const k of ['cleared','remaining','newIssue','clean']) {
      const card = document.createElement('div'), n = document.createElement('strong');
      n.textContent = counts[k] + '행';
      card.className = k;
      card.append(CSVRecheck.labels[k],n);
      metrics.append(card);
    }
    $('#pairScope').textContent = '공통 ' + common + '행의 보완 대상 ' + beforeHeld + ' → ' + afterHeld +
      '행 · 값 표기 변경 ' + changed + '행. 원본에만 있는 ' + counts.removed +
      '행과 수정본에만 있는 ' + counts.added + '행은 위 집계에서 제외했습니다.';
    $('#pairEvidence').textContent = '식별 기준 ' + result.fields.join(' · ') + ' / 검사 열 ' + result.value +
      '\n원본 ' + before.rows.length + '행 · 수정본 ' + after.rows.length + '행\n' +
      (example ? '가상 자료로 실행했습니다. 업로드한 파일은 사용하지 않았습니다.' :
        '원본 식별값 ' + before.fingerprint + '\n수정본 식별값 ' + after.fingerprint) +
      '\n검사 버전 ' + ReleaseVersion.revision;
    const rows = CSVRecheck.exportRows(result);
    const table = document.createElement('table');
    table.createCaption().textContent = '행별 비교 · 전체 ' + result.rows.length + '행 중 처음 ' +
      Math.min(result.rows.length,50) + '행';
    const heading = table.createTHead().insertRow();
    for (const title of rows[0]) {
      const th = document.createElement('th');
      th.scope = 'col';
      th.textContent = title;
      heading.append(th);
    }
    const body = table.createTBody();
    for (const values of rows.slice(1,51)) {
      const row = body.insertRow();
      for (const value of values) row.insertCell().textContent = value;
    }
    $('#pairTable').replaceChildren(table);
    link.href = StatisticsTools.csvURL(rows);
    link.download = example ? 'triguard-example-recheck.csv' : 'triguard-recheck.csv';
    link.hidden = false;
    comparison = result;
    $('#pairPick').hidden = !pending.length;
    if (pending.length) plan();
    $('#pairResult').hidden = false;
  }

  key.addEventListener('change', () => { reset(); file.disabled = !key.value; });
  file.addEventListener('change', async () => {
    const next = file.files[0];
    reset(false);
    if (!next || !input) return;
    const current = generation;
    error.textContent = '수정본을 읽는 중입니다.';
    try {
      const after = await readFile(next);
      if (current !== generation) return;
      error.textContent = '';
      show(input, after, {...options, id:key.value}, false);
    } catch (e) {
      if (current === generation) {
        reset();
        error.textContent = e.message;
      }
    }
  });
  $('#pairExample').addEventListener('click', () => {
    reset();
    budget.value = '2';
    const sample = CSVRecheck.example();
    show(sample.before,sample.after,sample.options,true);
  });
  budget.addEventListener('input',plan);
  $('#pairClear').addEventListener('click',() => reset());
  return configure;
}
