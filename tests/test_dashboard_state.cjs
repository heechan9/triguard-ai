const {test}=require('node:test');const assert=require('node:assert/strict');const s=require('../public-statistics/dashboard-state.js');
test('Shared state roundtrips Korean jurisdiction and tab',()=>{
 const u=new URL(s.link('https://example.com','/','경상북도',2019,'analysis'));
 assert.deepEqual(s.read(u.search,['서울특별시','경상북도'],[2025,2019]),{region:'경상북도',year:2019,tab:'analysis'});
});
test('Unsupported years regions and injected tab names use safe defaults',()=>{
 assert.deepEqual(s.read('?region=<script>&year=NaN&tab=../../bad',['서울특별시'],[2025]),{region:'서울특별시',year:2025,tab:'map'});
 assert.deepEqual(s.read('', ['서울특별시'],[2025]),{region:'서울특별시',year:2025,tab:'map'});
});

const brief = require('../public-statistics/research-brief.js');
const offices = {
  경상남도:['경남'], 제주특별자치도:['제주'], 광주광역시:['광주전남'], 전라남도:['광주전남'],
  경기도:['경인','경기북부'],
};
function snapshot() {
  const names = ['경기북부','경인','제주','광주전남','경남'];
  return {
    source:'web/data/risk_snapshot.json', source_sha256:'ab'.repeat(32),
    generated_at:'2026-09-02T00:00:00Z', weights:{인력:.4,감염병:.4,물자:.2}, limitations:[],
    regions:names.map((지방청,i) => {
      const score = [0,20,40,40,50][i];
      return {지방청,통합Risk:score, 인력Risk:score, 감염병DC:score, 물자Risk:score, 위험등급:score>=35?'주의':'정상'};
    }),
  };
}
test('Archived rankings preserve tied positions, order and the unmodified input', () => {
  const data = snapshot();
  const original = structuredClone(data);
  const rows = brief.rank(data, offices);
  assert.deepEqual(rows.map(r => r.rank),[1,2,2,4,5]);
  assert.deepEqual(rows.map(r => r.office),['경남','광주전남','제주','경인','경기북부']);
  assert.deepEqual(data, original);
  assert.ok(rows.at(-1).parts.every(p => p.share === null));
});
test('Shares use the sum of weighted components independently of rounded display scores', () => {
  const data = snapshot();
  Object.assign(data.regions[4],{통합Risk:45.29,인력Risk:16.29,감염병DC:86.73,물자Risk:20.43});
  const row = brief.rank(data,offices)[0];
  assert.equal(row.score,45.29);
  assert.deepEqual(row.parts.map(p=>p.share.toFixed(1)),['76.6','14.4','9.0']);
  assert.ok(Math.abs(row.parts.reduce((tot, p) => tot+p.share,0)-100)<1e-9);
});
test('A ranking requires the archived source path and a well-formed source digest', () => {
  for (const mutate of [
    d => delete d.source, d => d.source='other.json',
    d => delete d.source_sha256, d => d.source_sha256=null,
    d => d.source_sha256='a'.repeat(63), d => d.source_sha256='x'.repeat(64),
  ]) {
    const data = snapshot();
    mutate(data);
    assert.throws(() => brief.rank(data,offices), /출처/);
  }
});
test('No ranking for mismatched offices, grades, weights or invalid measurements', () => {
  for (const mutate of [
    d => d.regions.pop(), d => d.regions[0].지방청='경인', d => d.regions[0].지방청='미상',
    d => d.regions[0].인력Risk=NaN, d => d.regions[0].감염병DC=null, d => d.regions[0].통합Risk=1,
    d => d.regions[0].물자Risk=101, d => d.regions[0].위험등급='주의', d => d.weights.인력=.3,
    d => d.generated_at='no date', d => d.limitations=null,
  ]) {
    const d = snapshot();
    mutate(d);
    assert.throws(() => brief.rank(d,offices));
  }
});
test('Shared and split office choices are limited to their own provinces', () => {
  const url = new URL(s.link('https://test.invalid','/','경기도',2024,'details','경기북부'));
  const state = s.read(url.search,Object.keys(offices),[2025,2024]);
  assert.equal(brief.officeIn(state.region,url.searchParams.get('office'),offices),'경기북부');
  assert.equal(brief.officeIn('경기도','경남',offices),'경인');
  assert.equal(brief.officeIn('경기도','<img>',offices),'경인');
  assert.equal(brief.provinceFor('광주전남','전라남도',offices),'전라남도');
  assert.equal(brief.provinceFor('광주전남','경기도',offices),'광주광역시');
  assert.equal(s.read('',['경기도','경상남도'],[2025]).region,'경상남도');
});
