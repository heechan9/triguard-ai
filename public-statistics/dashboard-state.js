'use strict';
const DashboardState = (() => {
  const tabs = ['map','analysis','details','guide'];
  function read(search, provinces, years) {
    const p = new URLSearchParams(search);
    const fallback = provinces.includes('경상남도') ? '경상남도' : provinces[0];
    return {
      region: provinces.includes(p.get('region')) ? p.get('region') : fallback,
      year: years.includes(Number(p.get('year'))) ? Number(p.get('year')) : years[0],
      tab: tabs.includes(p.get('tab')) ? p.get('tab') : 'map',
    };
  }
  function link(origin, pathname, region, year, tab, office) {
    const u = new URL(pathname, origin);
    u.searchParams.set('region',region);
    u.searchParams.set('year',String(year));
    u.searchParams.set('tab',tabs.includes(tab) ? tab : 'map');
    if (office) u.searchParams.set('office',office);
    u.hash = 'map';
    return u.href;
  }
  return {read,link};
})();
if (typeof module !== 'undefined') module.exports = DashboardState;
