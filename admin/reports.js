// Input is the full filtered set, independent of the current archive page.
function buildRaceReport(kind, records) {
  'use strict';
  const groups = new Map();
  const columns = {
    groups: {race_name: 'Название', races: 'Заезды', passings: 'Проезды', laps: 'Круги',
      best_ms: 'Лучший круг', elapsed_ms: 'Время гонок', last_at: 'Последний старт'},
    podiums: {driver: 'Участник', tid: 'Чип', races: 'Старты', wins: '1-е место', second: '2-е место',
      third: '3-е место', podiums: 'Подиумы', laps: 'Круги', best_ms: 'Лучший круг'},
    fastest: {driver: 'Участник', tid: 'Чип', best_ms: 'Лучший круг', race_name: 'Заезд',
      started_at: 'Старт', mode: 'Режим'},
    protocol: {race_name: 'Заезд', started_at: 'Старт', position: 'Место', driver: 'Участник',
      tid: 'Чип', laps: 'Круги', best_ms: 'Лучший', avg_ms: 'Средний', best3_ms: '3 подряд', total_ms: 'Общее'},
  };
  const explanations = {
    groups: 'Заезды с одинаковым названием объединены. Время гонок указано без пауз.',
    podiums: 'Места взяты из итоговых протоколов. Участники различаются по имени и номеру чипа.',
    fastest: 'Один лучший зачётный круг для каждой пары имени и чипа. При равенстве показан более поздний заезд.',
    protocol: 'Места и показатели участников по каждому заезду. Фильтр не меняет распределение мест.',
  };

  let rows;
  if (kind === 'protocol') {
    rows = records;
  } else if (kind === 'groups') {
    for (const r of records) {
      if (!groups.has(r.race_name)) groups.set(r.race_name, {
        race_name: r.race_name, races: 0, passings: 0, laps: 0, best_ms: null, elapsed_ms: 0, last_at: r.started_at,
      });
      const group = groups.get(r.race_name);
      group.races++;
      group.passings += r.passings;
      group.laps += r.laps;
      group.elapsed_ms += r.elapsed_ms;
      group.last_at = Math.max(group.last_at, r.started_at);
      if (r.best_ms != null) group.best_ms = Math.min(group.best_ms ?? Infinity, r.best_ms);
    }
    rows = Array.from(groups.values());
  } else {
    for (const r of records) {
      const key = r.tid + ':' + r.driver;
      if (kind === 'fastest') {
        if (r.best_ms != null && r.best_ms < (groups.get(key)?.best_ms ?? Infinity)) groups.set(key, r);
        continue;
      }
      if (!groups.has(key)) groups.set(key, {
        driver: r.driver, tid: r.tid, races: 0, wins: 0, second: 0, third: 0, podiums: 0, laps: 0, best_ms: null,
      });
      const driver = groups.get(key);
      driver.races++;
      driver.laps += r.laps;
      if (r.position === 1) driver.wins++;
      if (r.position === 2) driver.second++;
      if (r.position === 3) driver.third++;
      if (r.position <= 3) driver.podiums++;
      if (r.best_ms != null) driver.best_ms = Math.min(driver.best_ms ?? Infinity, r.best_ms);
    }
    rows = Array.from(groups.values());
    if (kind === 'fastest') rows.sort((a,b) => a.best_ms - b.best_ms);
    else rows.sort((a,b) => b.wins - a.wins || b.second - a.second || b.third - a.third || b.laps - a.laps);
  }
  return {rows, columns: columns[kind], description: explanations[kind]};
}
