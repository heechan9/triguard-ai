'use strict';
// Compare two local CSV snapshots without altering either dataset.
const CSVRecheck = (() => {
  const labels = {
    cleared: '해소', remaining: '계속 보완', newIssue: '새 오류', clean: '양쪽 통과',
    removed: '원본에만 있음', added: '수정본에만 있음'
  };
  const regionKeys = ['지역', '연도', '단위', '출처'];

  function headers(data, stage) {
    const names = data.columns.map(s => s.trim());
    if (names.some(n => !n) || new Set(names).size !== names.length) {
      throw Error(stage + '의 빈 열 제목이나 공백 제거 후 중복된 열 제목을 확인하세요.');
    }
    return names;
  }

  function indexRows(data, names, fields, value, mode, stage, review, numeric) {
    const keys = fields.map(f => names.indexOf(f));
    const pos = names.indexOf(value);
    if (pos < 0 || keys.includes(-1)) throw Error(stage + '에 비교에 필요한 열이 없습니다.');
    const entries = new Map();
    const byRow = [];
    data.rows.forEach((row, i) => {
      const id = keys.map(k => row[k].trim());
      if (id.some(s => !s)) throw Error(stage + ' ' + (i+2) + '번 기록의 식별값이 비어 있습니다.');
      const key = JSON.stringify(id);
      if (entries.has(key)) {
        throw Error(stage + ' ' + entries.get(key).row + '번과 ' + (i+2) + '번의 식별값이 중복됩니다.');
      }
      const item = {id, row:i+2, value:row[pos], reasons:[]};
      entries.set(key, item);
      byRow.push(item);
    });
    const result = review(data, mode, pos, numeric);
    if (!result.checked || result.checked !== data.rows.length) {
      throw Error(stage + '의 열 제목과 검사 방식을 확인하세요.');
    }
    for (const issue of result.issues) byRow[issue.row-2].reasons.push(issue.reason);
    return entries;
  }

  function compare(before, after, options, review, numeric) {
    const {mode, id, column} = options;
    if (!['generic','regional'].includes(mode)) throw Error('검사 방식을 확인하세요.');
    const fields = mode === 'regional' ? regionKeys : [id];
    const value = mode === 'regional' ? '값' : column;
    if (fields.includes(value)) throw Error('식별 열과 검사할 수치 열을 다르게 선택하세요.');
    const left = headers(before,'원본'), right = headers(after,'수정본');
    if (left.length !== right.length || left.some(name => !right.includes(name))) {
      throw Error('두 파일의 열 제목 구성이 다릅니다. 같은 양식의 수정본을 선택하세요.');
    }
    const a = indexRows(before,left,fields,value,mode,'원본',review,numeric);
    const b = indexRows(after,right,fields,value,mode,'수정본',review,numeric);
    const rows = [];
    const counts = Object.fromEntries(Object.keys(labels).map(k => [k,0]));
    let changed = 0;
    function add(prior, next) {
      const was = prior?.reasons.length, now = next?.reasons.length;
      const state = !prior ? 'added' : !next ? 'removed' :
        was ? (now ? 'remaining' : 'cleared') : (now ? 'newIssue' : 'clean');
      counts[state]++;
      const edited = !!(prior && next && prior.value !== next.value);
      if (edited) changed++;
      rows.push({prior, next, state, edited});
    }
    for (const [k, prior] of a) add(prior, b.get(k));
    for (const [k, next] of b) if (!a.has(k)) add(undefined, next);
    const common = a.size - counts.removed;
    if (!common) throw Error('일치하는 식별값이 없어 비교를 보류합니다. 식별 열과 두 파일을 확인하세요.');
    const pending = rows.filter(r => r.next?.reasons.length).sort((x,y) => x.next.row-y.next.row);
    return {mode, fields, value, rows, counts, common, changed, pending,
      beforeHeld:counts.cleared + counts.remaining, afterHeld:counts.newIssue + counts.remaining};
  }

  // A row counts once toward the budget. Its first issue sets its queue.
  function allocate(pending, budget) {
    if (!Number.isInteger(budget) || budget < 1 || budget > 50) throw Error('1~50 사이의 정수로 입력하세요.');
    const limit = Math.min(pending.length, budget);
    const groups = new Map();
    for (const item of pending) {
      const reason = item.next.reasons[0];
      if (!groups.has(reason)) groups.set(reason, []);
      groups.get(reason).push(item);
    }
    const rotated = [];
    for (let i = 0; rotated.length < limit; i++) {
      for (const group of groups.values()) {
        if (group[i]) rotated.push(group[i]);
        if (rotated.length === limit) break;
      }
    }
    const summarize = list => ({
      records:list.map(item => item.next.row),
      types:new Set(list.flatMap(item => item.next.reasons)).size
    });
    return {limit, first:summarize(pending.slice(0,limit)), rotated:summarize(rotated)};
  }

  function exportRows(result) {
    return [
      [...result.fields.map(f => '식별값 (' + f + ')'), '검사 열', '구분', '원본 기록', '수정본 기록', '원본 값', '수정본 값',
        '값 표기 변경', '원본 보완 사유', '수정본 보완 사유'],
      ...result.rows.map(({prior, next, state, edited}) => [
        ...(prior ?? next).id, result.value, labels[state], prior?.row ?? '', next?.row ?? '',
        prior?.value ?? '', next?.value ?? '', prior && next ? (edited ? '변경' : '동일') : '비교 제외',
        prior?.reasons.join(' / ') ?? '', next?.reasons.join(' / ') ?? ''
      ])
    ];
  }

  function example() {
    const before = {columns:['ID','건수'],rows:[
      ['A','잘못 입력'],['B','x'],['C',''],['D','12'],['E',''],['F','8'],['G','x']
    ]};
    const after = {columns:['ID','건수'],rows:[
      ['B','x'],['C','확인 중'],['A','10'],['D',''],['E','4'],['F','9'],['H','1']
    ]};
    return {before, after, options:{mode:'generic', id:'ID', column:'건수'}};
  }
  return {compare, allocate, exportRows, labels, example};
})();
if (typeof module !== 'undefined') module.exports = CSVRecheck;
