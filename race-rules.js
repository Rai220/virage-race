// The live leaderboard and the local archive use the same lap windows and placement rules.
window.raceRules = (() => {
  'use strict';
  const starts = {mass: 'Массовый', staggered: 'Раздельный', named: 'По именам'};
  const scores = {laps: 'Круги и время', best3: 'Три круга подряд', bestLap: 'Лучший круг'};

  function metrics(laps) {
    let sum = 0, best = null, triple = null, first = null;
    for (let i = 0; i < laps.length; i++) {
      sum += laps[i];
      if (best === null || laps[i] < best) best = laps[i];
      if (i < 2) continue;
      const value = laps[i - 2] + laps[i - 1] + laps[i];
      if (triple === null || value < triple) {
        triple = value;
        first = i - 1; // 1-based lap number
      }
    }
    return {
      best_ms: best, avg_ms: laps.length ? Math.round(sum / laps.length) : null,
      last_ms: laps[laps.length - 1] ?? null,
      best3_ms: triple, best3_from: first, best3_to: first === null ? null : first + 2,
      best3_laps: first === null ? [] : laps.slice(first - 1, first + 2),
    };
  }

  function rank(rows, scoring) {
    const key = scoring === 'best3' ? 'best3_ms' : scoring === 'bestLap' ? 'best_ms' : null;
    function compare(a, b) {
      if (!key) return b.laps - a.laps || a.total_ms - b.total_ms;
      if (a[key] === b[key]) return 0;
      return (a[key] ?? Infinity) - (b[key] ?? Infinity);
    }
    rows.sort((a,b) => compare(a,b) || a.tid - b.tid);
    rows.forEach((r,i) => {
      const valid = key ? r[key] != null : r.laps > 0;
      r.position = !valid ? null : i && !compare(rows[i - 1], r) ? rows[i - 1].position : i + 1;
    });
    return rows;
  }

  return {starts, scores, metrics, rank};
})();
