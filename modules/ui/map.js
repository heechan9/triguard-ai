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
  const series = ['#78a9de', '#57c9b3', '#ad9be3'];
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
  const decimal = new Intl.NumberFormat('ko-KR',{minimumFractionDigits:2, maximumFractionDigits:2});
  const fmt = n => n === undefined ? '자료 없음' : decimal.format(n);
  let median;
  const tip = $('.tip');

  const wall = $('.wall');
  const display = $('.display');
  const source = simulation ? '가상 자료' : data.publicFiles ? '공개 통계' : '업로드 자료';

  // The dialog moves the actual map, retaining the selected indicator and province.
  // Keep a placeholder while the map is in the top layer so Streamlit doesn't scroll.
  const dock = $('.dock');
  const expand = $('.expand');
  const clock = new Intl.DateTimeFormat('en-GB', {
    timeZone:'Asia/Seoul', hour:'2-digit', minute:'2-digit', second:'2-digit'
  });
  const time = $('time');
  const tick = () => { time.textContent = clock.format(new Date()); };
  let timer;
  $('.source').textContent = data.publicFiles ? '공개 자료 ' + data.publicFiles + '개 파일 · 수동 갱신' : source;
  $('.fixed').textContent = source + ' 기반 · 실시간 연동 없음';
  const periods = $('.periods');
  periods.replaceChildren();
  if (data.periods.length) periods.append(make('span','','자료 기준'));
  data.periods.forEach(([name,date], i) => {
    if (i) periods.append(make('i'));
    periods.append(make('b','',name+' '+date));
  });
  expand.onclick = () => {
    tip.hidden = true;
    dock.style.minHeight = dock.offsetHeight + 'px';
    $('.outlet').append(display);
    tick();
    timer = setInterval(tick, 1000);
    wall.showModal();
    wall.scrollTop = 0;
  };
  $('.close').onclick = () => wall.close();
  wall.onclose = () => {
    clearInterval(timer);
    tip.hidden = true;
    dock.append(display);
    dock.style.minHeight = '';
    expand.focus({preventScroll:true});
  };

  // One entry per office, including both offices where a province is shared.
  const counts = $('.counts');
  const [caution, danger] = data.thresholds;
  const countsInfo = [
    ['전체', simulation ? '가상 지방청' : '분석 대상 지방청', 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z'],
    ['위험', danger+'점 이상', 'M10 4a2.3 2.3 0 0 1 4 0l8 14a2 2 0 0 1-2 3H4a2 2 0 0 1-2-3Z M12 9v4m0 4v.2'],
    ['주의', caution+'점 이상 '+danger+'점 미만', 'M12 7.5v5.4m0 3.4v.2'],
    ['정상', caution+'점 미만', 'M7.5 12l3.1 3.2 6-6.4']
  ];
  counts.replaceChildren();
  for (const [label,caption,path] of countsInfo) {
    const n = label === '전체' ? rank.length : rank.filter(k => scores[k].grade === label).length;
    const card = make('div','count');
    card.dataset.grade = label;
    const icon = svg('svg',{viewBox:'0 0 24 24','aria-hidden':true});
    if (label === '주의' || label === '정상') icon.append(svg('circle',{cx:12,cy:12,r:9.5}));
    icon.append(svg('path',{d:path}));
    const text = make('div','k-text');
    text.append(make('span','',label === '전체' ? '전체 권역' : label+' 지역'), make('small','',caption));
    card.append(icon,text,make('b','',n));
    counts.append(card);
  }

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
    const halo = svg('circle', {class:'halo', cx:x, cy:y, r:15});
    marker.append(line, dot, halo, svg('rect', {x:tx-32, y:ty-15, width:64, height:30, rx:4}), text);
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

  function selectOffice(name) {
    select(match(name), name);
    // Keep the updated detail visible when the panels stack on mobile.
    const detail = $('.selected');
    const bounds = detail.getBoundingClientRect();
    if (bounds.bottom > window.innerHeight || bounds.top < 0) {
      detail.scrollIntoView({block:'center'});
    }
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
    const badge = make('span','badge',layer === 0 ? grade : '통합 ' + grade);
    badge.dataset.grade = grade;
    officeLine.append(badge);
    const reading = make('div','reading');
    reading.append(make('strong','',fmt(values[layer])),
      make('span','unit','/ 100'), make('span','metric',labels[layer] + ' 점수'));
    article.append(reading);
    // Compare the displayed scores and median, rounded to the same precision.
    const gap = Number(fmt(values[layer])) - Number(fmt(median));
    const delta = make('div','delta','권역 중앙값 ' + fmt(median) + '점 대비');
    delta.append(make('b','', (gap > 0 ? '+' : '') + fmt(gap) + '점'));
    article.append(delta);
    if (layer === 0) {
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

  // The upload window covers all offices. An office may be absent from its last round.
  const rounds = Object.values(data.prior).flat().map(([step]) => step);
  let viewedPoint;

  function trend(place, preferred) {
    const offices = present(place);
    const section = $('.history');
    section.hidden = simulation || !offices.length;
    if (section.hidden) return;
    const office = offices.includes(preferred) ? preferred : offices[0];
    board.dataset.office = office;
    const picker = $('.hist-office');
    picker.hidden = offices.length < 2;
    picker.replaceChildren(...offices.map(o => new Option(o, o)));
    picker.value = office;
    picker.onchange = () => trend(place, picker.value);
    const chartBox = $('.timeseries');
    const prior = data.prior[office];
    const points = prior ? [...prior, [null, scores[office].values[0]]] : data.counts[office];
    const title = prior || !points ? '통합 점수 추이' : '병역판정 인원 추이';
    $('.hist-head h2 span').textContent = title;
    $('.hist-unit').textContent = prior ? '이전 CSV · 점' : points ? '처분인원 · 명' : '';
    chartBox.replaceChildren();
    if (!points) {
      chartBox.textContent = '지도 아래에서 이전 통합 점수 CSV를 연결하면 추이를 볼 수 있습니다.';
      return;
    }
    const count = new Intl.NumberFormat('ko-KR');
    const displayValue = v => prior ? fmt(v) + '점' : count.format(v) + '명';
    const label = t => t === null ? '이번' : String(t) + (prior ? '회' : '');
    const period = t => prior ? label(t) : t + '년';
    // Use one continuity rule for the line, point readout and accessible description.
    // "이번" is compared only with a recorded score in the final CSV round.
    const first = prior ? Math.min(...rounds) : points[0][0];
    const gaps = points.map(([t], i) => {
      const from = i ? points[i-1][0] + 1 : first;
      const to = t === null ? Math.max(...rounds) : t - 1;
      if (from > to) return '';
      return (from === to ? '' : from + '–') + period(to) + ' 자료 없음';
    });
    const change = i => {
      if (gaps[i]) return gaps[i];
      if (!i) return '표시 구간 시작';
      const [before, previous] = points[i-1];
      const now = points[i][1];
      // Use the displayed precision for scores, including decimal ties.
      const diff = prior ? Number(fmt(now)) - Number(fmt(previous)) : now - previous;
      return (prior ? label(before) : '전년') + ' 대비 ' + (diff > 0 ? '+' : '') + displayValue(diff);
    };
    const wideLabels = prior && points.length > 4 && points.some(([t]) => t > 9999);
    const description = points.map(([t, v]) => label(t) + ' ' + displayValue(v))
      .concat(gaps.filter(Boolean)).join(', ');
    const values = points.map(p => p[1]);
    const min = Math.min(...values), max = Math.max(...values);
    const step = prior ? 5 : Math.pow(10, Math.max(0, Math.floor(Math.log10(Math.max(1, max - min))) - 1));
    const low = Math.max(0, Math.floor(min / step - 0.5) * step);
    const high = Math.min(prior ? 100 : Infinity, Math.ceil(max / step + 0.5) * step);
    const ticks = [high, Math.round((high + low) / 2), low];
    const left = Math.max(32, count.format(high).length * 7 + 12);
    const x = i => left + (310 - left) * i / (values.length - 1);
    const y = v => 10 + (high - v) * 76 / (high - low);
    const chart = svg('svg', {viewBox:'0 0 336 115', role:'img', 'aria-label':office+' '+title+' · '+description});
    const addText = (x,y,t,align='middle') => {
      const text = svg('text', {x,y,'text-anchor':align,class:'axis'});
      text.textContent = t;
      chart.append(text);
      return text;
    };
    const defs = svg('defs', {});
    const shade = svg('linearGradient', {id:'hist-shade',x1:'0%',y1:'0%',x2:'0%',y2:'100%'});
    for (const [offset,opacity] of [['0%','.27'],['100%','.015']]) {
      shade.append(svg('stop', {offset,'stop-color':'#53d6bb','stop-opacity':opacity}));
    }
    defs.append(shade);
    chart.append(defs);
    for (const v of new Set(ticks)) {
      addText(left-10,y(v)+4,count.format(v),'end');
      chart.append(svg('path', {d:'M'+left+' '+y(v)+'H319',class:'guide'}));
    }
    let start = 0;
    for (let i = 1; i <= points.length; i++) {
      if (i < points.length && !gaps[i]) continue;
      const line = values.slice(start,i).map((v,j) => x(start+j)+','+y(v)).join(' ');
      if (i-start > 1) {
        chart.append(svg('polygon', {points:line+' '+x(i-1)+',86 '+x(start)+',86',fill:'url(#hist-shade)'}));
        chart.append(svg('polyline', {points:line,fill:'none',stroke:'#67d9bf','stroke-width':2.1,'stroke-linejoin':'round'}));
      }
      start = i;
    }
    const guide = svg('line', {class:'cursor', y1:5, y2:89});
    chart.append(guide);
    const marks = points.map(([t,v], i) => {
      if (i && gaps[i]) {
        const gap = svg('g',{class:'break-mark', transform:'translate('+x(i-.5)+' 48)'});
        const reason = svg('title', {});
        reason.textContent = gaps[i];
        gap.append(reason, svg('rect',{x:-14,y:-18,width:28,height:36,fill:'transparent'}),
          svg('path',{d:'M-5 5l4 -10m2 10l4 -10'}));
        gap.onclick = e => {e.stopPropagation(); show(i);};
        chart.append(gap);
      }
      const point = svg('circle',{cx:x(i), cy:y(v), r:3.6});
      const hint = svg('title',{});
      hint.textContent = label(t)+' · '+displayValue(v);
      point.append(hint);
      chart.append(point);
      return {point, axis:addText(x(i),108,label(t))};
    });

    // The native picker and tapping anywhere in a point's column do the same thing.
    const readout = make('div','hist-reading');
    const when = make('select','hist-period');
    when.setAttribute('aria-label', office + ' ' + title + ' 시점');
    points.forEach(([t], i) => when.add(new Option(period(t), String(i))));
    const amount = make('strong');
    const delta = make('span');
    readout.append(when, amount, delta);
    function show(i) {
      viewedPoint = {office, index:i};
      when.selectedIndex = i;
      amount.textContent = displayValue(values[i]);
      delta.textContent = change(i);
      delta.classList.toggle('missing', Boolean(gaps[i]));
      guide.setAttribute('x1', x(i));
      guide.setAttribute('x2', x(i));
      marks.forEach(({point, axis}, j) => {
        point.classList.toggle('now', i === j);
        axis.classList.toggle('now', i === j);
        if (wideLabels) {
          const parity = points[i][0] === null ? 0 : i % 2;
          const visible = points[j][0] === null || j % 2 === parity;
          axis.setAttribute('visibility', visible ? 'visible' : 'hidden');
        }
      });
    }
    when.onchange = () => show(when.selectedIndex);
    chart.onclick = e => {
      // SVG may be letterboxed in the full-screen panel.
      const here = new DOMPoint(e.clientX, e.clientY).matrixTransform(chart.getScreenCTM().inverse());
      const nearest = Math.round((here.x - left) / (x(1) - left));
      show(Math.max(0, Math.min(points.length-1, nearest)));
    };
    chartBox.append(readout, chart);
    show(viewedPoint?.office === office ? viewedPoint.index : points.length-1);
  }

  function select(place, preferred) {
    selected = place;
    trend(place, preferred);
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
      const from = [54, 86, 130], to = [87, 210, 178];
      return 'rgb(' + from.map((v,i) => Math.round(v+(to[i]-v)*t)).join(',') + ')';
    };
    const defs = $('.map defs');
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
    $('.note').textContent = '지도 안내' +
      ' · 지도 색은 선택한 지표의 최솟값과 최댓값을 기준으로 합니다. 사선은 두 지방청이 나눠 관할하는 지역입니다.' +
      (noData ? ' 회색은 자료 없음입니다.' : '') +
      (index === 3 && !simulation ? ' 물자 점수는 전국 공통입니다.' : '') + ' 경계 기준 2018년.';
    values.sort((a,b) => a-b);
    const mid = Math.floor(values.length/2);
    median = (values[mid] + values[Math.floor((values.length-1)/2)]) / 2;
    select(selected, board.dataset.office);
  }

  selector.replaceChildren();
  $('.land').replaceChildren();
  $('.markers').replaceChildren();
  $('.leaders').replaceChildren();
  [...places].sort((a,b) => a.label.localeCompare(b.label,'ko')).forEach(buildPlace);
  let placeRank = 0;
  for (const [i,name] of rank.entries()) {
    if (!i || scores[name].values[0] !== scores[rank[i-1]].values[0]) placeRank = i+1;
    const btn = make('button','leader');
    btn.dataset.office = name;
    btn.classList.toggle('secondary', placeRank > 3);
    const {grade,values} = scores[name];
    btn.dataset.grade = grade;
    btn.setAttribute('aria-label', placeRank + '위 ' + name + ' ' + fmt(values[0]) + ' ' + grade);
    const track = make('span','track');
    const fill = make('em');
    fill.style.width = values[0] + '%';
    track.append(fill);
    btn.append(make('i','',String(placeRank).padStart(2,'0')), make('span','',name), track,
      make('b','',fmt(values[0])), make('span','status',grade));
    btn.onclick = () => selectOffice(name);
    $('.leaders').append(btn);
  }
  selector.onchange = () => select(places.find(place => place.code === selector.value));
  options.forEach((button,i) => {button.onclick = () => changeLayer(i);});
  changeLayer(layer);
  return () => { clearInterval(timer); if (wall.open) wall.close(); };
}
