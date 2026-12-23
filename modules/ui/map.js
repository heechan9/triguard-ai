// Streamlit v2 supplies structured data separately from these static assets.
export default function render({ parentElement, data }) {
  const { places, scores, simulation } = data;
  const $ = selector => parentElement.querySelector(selector);
  const make = (tag, cls, value) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (value !== undefined) el.textContent = value;
    return el;
  };
  const svg = (tag, attrs) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    return el;
  };
  const labels = ['통합', '인력', '감염병', '물자'];
  const series = ['#3886cc', '#0b9d8a', '#8677ce'];
  const rank = Object.keys(scores).sort().sort((a, b) => scores[b].values[0] - scores[a].values[0]);
  const match = office => places.find(p => p.offices.includes(office));
  const board = $('.board');
  const selector = $('#province');
  const options = [...parentElement.querySelectorAll('.layers button')];
  const regions = new Map();
  let selected = places.find(p => p.code === board.dataset.place) || match(rank[0]);
  let layer = Number(board.dataset.layer || 0);
  const present = p => p.offices.filter(office => Object.hasOwn(scores, office));
  const value = office => scores[office]?.values[layer];
  const fmt = n => n === undefined ? '자료 없음' : n.toFixed(2);
  const tip = $('.tip');

  function hover(event, place) {
    if (event.pointerType === 'touch') return;
    const bounds = $('.sea').getBoundingClientRect();
    tip.textContent = [place.name + ' · ' + labels[layer], ...place.offices.map(
      name => name + '   ' + fmt(value(name)))].join('\n');
    tip.hidden = false;
    const x = event.clientX - bounds.left, y = event.clientY - bounds.top;
    tip.style.left = Math.max(0, x + 16 + tip.offsetWidth > bounds.width ? x - tip.offsetWidth - 16 : x + 16) + 'px';
    tip.style.top = Math.max(0, Math.min(y - 16, bounds.height - tip.offsetHeight)) + 'px';
  }

  function buildPlace(place) {
    const {code, name, label, anchor: [x,y], row, path} = place;
    selector.add(new Option(name, code));
    const area = svg('g', {class:'area', tabindex:0, role:'button', 'data-code':code});
    const shape = svg('path', {d:path, class:'shape'});
    area.append(shape);
    const marker = svg('g', {class:'marker', 'aria-hidden':true, 'data-label':label});
    const west = row < 0, tx = west ? 80 : 511, ty = Math.abs(row);
    const line = svg('path', {d:'M' + x + ',' + y + ' L' + (west ? 170 : 433) + ',' + ty + ' H' + (west ? tx+39 : tx-39)});
    const dot = svg('circle', {cx:x, cy:y, r:3});
    const text = svg('text', {x:tx, y:ty, dy:'.34em'});
    text.textContent = label;
    marker.append(line, dot, svg('rect', {x:tx-37, y:ty-16, width:74, height:32, rx:9}), text);
    for (const el of [area, marker]) {
      el.onclick = () => select(place);
      el.onpointermove = e => hover(e, place);
      el.onpointerleave = () => {tip.hidden = true;};
    }
    area.onkeydown = e => {
      if (e.key === 'Enter' || e.key === ' ') {e.preventDefault(); select(place);}
    };
    regions.set(code, {area, marker, dot, shape});
    $('.land').append(area);
    $('.markers').append(marker);
  }

  function officeDetails(office) {
    const article = make('article');
    const officeLine = make('div','office',office + ' 지방청');
    article.append(officeLine);
    if (!scores[office]) {
      article.append(make('small','', '해당 권역의 자료가 없습니다.'));
      return article;
    }
    const {grade, values} = scores[office];
    const badge = make('span','badge','통합 ' + grade);
    badge.dataset.grade = grade;
    officeLine.append(badge);
    const reading = make('div','reading');
    reading.append(make('strong','',fmt(values[layer])), make('span','','/ 100'), make('span','',labels[layer] + ' 점수'));
    article.append(reading);
    if (layer === 0) {
      const [caution, danger] = data.thresholds;
      const bands = make('div','bands');
      bands.setAttribute('aria-label','통합 점수 ' + caution + '점부터 주의, ' + danger + '점부터 위험');
      bands.style.setProperty('--c', caution + '%');
      bands.style.setProperty('--d', danger + '%');
      const pin = make('i');
      pin.style.left = values[0] + '%';
      bands.append(pin);
      for (const mark of [0, caution, danger, 100]) {
        const label = make('span','',String(mark));
        if (mark !== 100) label.style.left = mark + '%';
        bands.append(label);
      }
      article.append(bands);
    }
    for (let i = 1; i < labels.length; ++i) {
      const bar = make('div','scale' + (i === layer ? ' current' : ''));
      const track = make('i'), fill = make('em');
      fill.style.width = values[i] + '%';
      fill.style.setProperty('--series',series[i-1]);
      track.append(fill);
      bar.append(make('span','',labels[i]),track,make('b','',fmt(values[i])));
      article.append(bar);
    }
    return article;
  }

  function select(place) {
    selected = place;
    tip.hidden = true;
    board.dataset.place = place.code;
    selector.value = place.code;
    for (const item of places) {
      const active = item === place;
      const region = regions.get(item.code);
      region.area.setAttribute('aria-pressed', String(active));
      region.dot.setAttribute('r', active ? 7 : 3);
      region.marker.classList.toggle('active', active);
    }
    const panel = $('.details');
    panel.classList.toggle('multiple', place.offices.length > 1);
    panel.replaceChildren(...place.offices.map(officeDetails));
    const related = places.filter(item => item.offices.some(name => place.offices.includes(name)));
    if (related.length > 1) {
      panel.append(make('small','',related.map(p => p.label).join('·') + ' 전체에 같은 지방청 점수를 표시합니다.'));
    }
    if (place.offices.length > 1) panel.append(make('small','','두 지방청의 점수를 따로 표시합니다.'));
    for (const row of parentElement.querySelectorAll('.leader')) {
      row.setAttribute('aria-pressed', String(place.offices.includes(row.dataset.office)));
    }
  }

  function changeLayer(index) {
    layer = index;
    board.dataset.layer = String(index);
    options.forEach((button,i) => button.setAttribute('aria-pressed', String(i === layer)));
    const values = rank.map(value), lo = Math.min(...values), hi = Math.max(...values);
    // The palette encodes the current metric's observed range, not the integrated grade.
    const color = score => {
      if (score === undefined) return '#455565';
      const t = hi === lo ? 0.5 : (score-lo)/(hi-lo);
      const from = [49, 94, 139], to = [69, 238, 186];
      return 'rgb(' + from.map((v,i) => Math.round(v+(to[i]-v)*t)).join(',') + ')';
    };
    const defs = $('defs');
    defs.replaceChildren();
    for (const place of places) {
      const {area,shape} = regions.get(place.code);
      const colors = place.offices.map(name => color(value(name)));
      let paint = colors[0];
      if (colors.length === 2) {
        const id = 'jurisdiction-' + place.code;
        const stripe = svg('pattern', {id, width:12, height:12, patternUnits:'userSpaceOnUse',patternTransform:'rotate(32)'});
        stripe.append(svg('rect',{width:12,height:12,fill:colors[0]}), svg('rect',{width:6,height:12,fill:colors[1]}),
                      svg('path',{d:'M6 0V12',stroke:'#b8f2fc','stroke-opacity':0.6,'stroke-width':1.25}));
        defs.append(stripe);
        paint = 'url(#' + id + ')';
      }
      shape.setAttribute('fill',paint);
      const description = place.offices.map(office => office + ' ' + fmt(value(office))).join(', ');
      area.setAttribute('aria-label',place.name + ' ' + labels[layer] + ' 점수 · ' + description);
    }
    $('.layer-name').textContent = labels[layer] + ' 점수';
    $('.min').textContent = fmt(lo);
    $('.max').textContent = hi === lo ? '동일' : fmt(hi);
    $('.ramp i').style.background = 'linear-gradient(90deg,' + color(lo) + ',' + color(hi) + ')';
    const noData = places.some(p => present(p).length !== p.offices.length);
    $('.note').textContent = (simulation ? '가상 자료' : data.uploaded ? '업로드 자료' : '공개 통계 기반') +
      ' · 색은 선택 지표의 최솟값과 최댓값을 기준으로 표시합니다. 사선은 두 지방청의 점수입니다.' +
      (noData ? ' 회색은 자료 없음입니다.' : '') +
      (index === 3 && !simulation ? ' 물자 점수는 전국 공통입니다.' : '') + ' 경계 기준 2018년.';
    select(selected);
  }

  selector.replaceChildren();
  $('.land').replaceChildren();
  $('.markers').replaceChildren();
  $('.leaders').replaceChildren();
  [...places].sort((a,b) => a.label.localeCompare(b.label,'ko')).forEach(buildPlace);
  for (const [i,name] of rank.slice(0,3).entries()) {
    const btn = make('button','leader');
    btn.dataset.office = name;
    btn.append(make('i','','0'+(i+1)),make('span','',name),make('b','',fmt(scores[name].values[0])));
    btn.onclick = () => select(match(name));
    $('.leaders').append(btn);
  }
  selector.onchange = () => select(places.find(place => place.code === selector.value));
  options.forEach((button,i) => {button.onclick = () => changeLayer(i);});
  changeLayer(layer);
}
