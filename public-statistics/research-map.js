'use strict';

// Interior callout anchors in the same projection as modules/korea_map.py.
// Boundary geometry comes from the existing, local 17-province GeoJSON.
const ResearchMap = (() => {
  const anchors = {
    11:['서울특별시',248,106], 21:['부산광역시',384,297], 22:['대구광역시',352,244],
    23:['인천광역시',228,115], 24:['광주광역시',239,300], 25:['대전광역시',275,205],
    26:['울산광역시',396,268], 29:['세종특별자치시',266,187], 31:['경기도',273,130],
    32:['강원도',337,86], 33:['충청북도',301,170], 34:['충청남도',232,188],
    35:['전라북도',253,253], 36:['전라남도',248,328], 37:['경상북도',372,197],
    38:['경상남도',327,282], 39:['제주특별자치도',220,444],
  };
  function hasAnchor({properties:{code,name}}) {
    return typeof code === 'string' && Object.hasOwn(anchors, code) && anchors[code][0] === name;
  }
  const svg = (type, attrs) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', type);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    return el;
  };

  function outline(geometry) {
    const polygons = geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.coordinates;
    const scale = 81 * Math.cos(36 * Math.PI / 180);
    return polygons.flat().map(ring => 'M' + ring.map(([lon,lat]) => {
      const x = 300 + (lon - 127.78)*scale;
      const y = 20 + (38.62 - lat)*81;
      return x.toFixed(2)+','+y.toFixed(2);
    }).join(' ') + 'Z').join('');
  }

  function draw(geo, onPick) {
    const root = svg('svg', {viewBox:'0 0 820 526', role:'group',
      'aria-label':'시도 선택 지도. Tab 키로 이동하고 Enter 키로 선택하세요.'});
    // The locally bundled relief is decorative, not elevation or risk data.
    root.innerHTML = `
      <defs>
        <linearGradient id="land" x2=".44" y2="1">
          <stop stop-color="#86a8b9"/><stop offset=".5" stop-color="#527a97"/><stop offset="1" stop-color="#244363"/>
        </linearGradient>
        <linearGradient id="highlight" x2=".5" y2=".9">
          <stop stop-color="#7bffe2"/><stop offset=".5" stop-color="#24ceb1"/><stop offset="1" stop-color="#0a907f"/>
        </linearGradient>
        <pattern id="relief" x="90" y="0" width="480" height="490" patternUnits="userSpaceOnUse">
          <image href="/relief.webp" width="480" height="490" preserveAspectRatio="none"/>
        </pattern>
      </defs>
      <g transform="translate(13 -4) scale(1.31 1.036)" stroke-linejoin="round" fill-rule="evenodd">
        <g class="land-base" fill="#284e65" stroke="#94c5c9" aria-hidden="true" pointer-events="none">
          <path id="coast" transform="translate(1 12)"/>
          <use href="#coast" y="-4" fill="#284e65"/>
        </g>
        <g class="provinces"></g>
        <g aria-hidden="true" pointer-events="none">
          <use href="#coast" x="-1" y="-12" class="terrain"/>
          <g fill="url(#highlight)" stroke="#cefff2"><path id="raised" stroke-width="1.5"/>
          <use href="#raised" class="terrain"/></g>
        </g>
      </g>
      <g class="leader" aria-hidden="true" pointer-events="none">
        <path stroke="#acffe9" fill="none" stroke-width="1.7"/>
        <circle class="tip" r="2.5" fill="#70efce"/>
        <circle r="17" stroke="#dffff9" fill="none"/>
        <circle r="8" stroke="#fff" stroke-width="3" fill="#071e32"/>
      </g>`;
    let coast = '';
    for (const feature of geo.features) {
      const {name,code} = feature.properties;
      const d = outline(feature.geometry);
      coast += d;
      const p = svg('path',{d, class:'province', tabindex:0, role:'button',
        'data-province':name, 'data-code':code, 'aria-label':name+' 공개 통계 보기'});
      const title = svg('title',{});
      title.textContent = name;
      p.append(title);
      p.addEventListener('click', () => onPick(name));
      p.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onPick(name);
        }
      });
      root.querySelector('.provinces').append(p);
    }
    root.querySelector('#coast').setAttribute('d',coast);
    document.getElementById('publicMap').replaceChildren(root);
  }

  function highlight(name, related, office, rank) {
    const root = document.querySelector('#publicMap svg');
    if (!root) return;
    let anchor, shape = '';
    for (const p of root.querySelectorAll('.province')) {
      const active = related.includes(p.dataset.province);
      if (p.dataset.province === name) anchor = anchors[p.dataset.code];
      if (active) shape += p.getAttribute('d');
      p.classList.toggle('selected',active);
      p.setAttribute('aria-pressed',String(p.dataset.province === name));
    }
    root.querySelector('#raised').setAttribute('d',shape);
    const [,lonX,latY] = anchor;
    const x = 13 + lonX*1.31;
    const y = latY*1.036 - 4;
    // Keep the callout clear of the offshore islands at the label edge.
    const endY = y < 175 ? 64 : Math.max(170, Math.min(y-44,436));
    root.querySelector('.leader path').setAttribute('d',`M${x},${y} L597,${endY} H664`);
    const tip = root.querySelector('.tip');
    tip.setAttribute('cx',664);
    tip.setAttribute('cy',endY);
    for (const dot of root.querySelectorAll('.leader circle:not(.tip)')) {
      dot.setAttribute('cx',x);
      dot.setAttribute('cy',y);
    }
    const label = document.getElementById('mapLabel');
    label.style.top = endY / 526 * 100 + '%';
    label.querySelector('span').textContent = rank ? '점검 '+rank+'순위' : '선택 권역';
    label.querySelector('strong').textContent = office+' 지방청';
    label.hidden = false;
  }
  return {draw,highlight,hasAnchor};
})();
