'use strict';

// Only the archived components enter the attribution. Never use the current
// exam year, a user's CSV or regional procurement records to rebuild a score.
const ResearchBrief = (() => {
  const fields = [
    ['감염병', '감염병DC', 'health'],
    ['인력', '인력Risk', 'staff'],
    ['물자', '물자Risk', 'supply'],
  ];

  function composition(row, weights) {
    const parts = fields.map(([name, key, kind]) => ({
      name, kind, value: row[key], weight: weights[name], points: row[key] * weights[name],
    }));
    const total = parts.reduce((sum, p) => sum + p.points, 0);
    for (const p of parts) p.share = total > 0 ? p.points / total * 100 : null;
    return parts;
  }

  function rank(snapshot, offices) {
    const names = new Set(Object.values(offices).flat());
    const rows = snapshot.regions;
    // Validate the exporter's source fields before displaying them as provenance.
    if (snapshot.source !== 'web/data/risk_snapshot.json' ||
        typeof snapshot.source_sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(snapshot.source_sha256)) {
      throw Error('연구 결과 출처 형식 오류');
    }
    if (!Array.isArray(rows) || rows.length !== names.size ||
        !Array.isArray(snapshot.limitations) || typeof snapshot.generated_at !== 'string' ||
        !Number.isFinite(Date.parse(snapshot.generated_at)) || Object.keys(snapshot.weights ?? {}).length !== 3 ||
        snapshot.weights?.인력 !== .4 || snapshot.weights?.감염병 !== .4 || snapshot.weights?.물자 !== .2) {
      throw Error('연구 자료 구성 오류');
    }
    const ranked = rows.map(row => {
      if (!names.delete(row.지방청) || !['통합Risk', ...fields.map(f => f[1])].every(key =>
        Number.isFinite(row[key]) && row[key] >= 0 && row[key] <= 100)) {
        throw Error('연구 점수 또는 관할 오류');
      }
      const expected = row.통합Risk >= 60 ? '위험' : row.통합Risk >= 35 ? '주의' : '정상';
      if (row.위험등급 !== expected) throw Error('기존 연구 등급 불일치');
      const parts = composition(row, snapshot.weights);
      // Match the exporter's tolerance for archived, rounded values.
      if (Math.abs(parts.reduce((sum, p) => sum + p.points, 0) - row.통합Risk) > .02) {
        throw Error('연구 점수 구성 불일치');
      }
      return { office: row.지방청, score: row.통합Risk, grade: row.위험등급, parts };
    }).sort((a,b) => b.score - a.score || a.office.localeCompare(b.office,'ko'));
    ranked.forEach((item, i) => {
      item.rank = i && item.score === ranked[i-1].score ? ranked[i-1].rank : i+1;
    });
    return ranked;
  }

  function officeIn(region, preferred, offices) {
    const group = offices[region];
    return group.includes(preferred) ? preferred : group[0];
  }

  function provinceFor(office, current, offices) {
    if (offices[current]?.includes(office)) return current;
    return Object.keys(offices).find(region => offices[region].includes(office));
  }

  return {rank, composition, officeIn, provinceFor};
})();
if (typeof module !== 'undefined') module.exports = ResearchBrief;
