(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const SIZE = 30;
  let pageSize = SIZE, detailId, latestId;
  const raceName = race => race.name?.trim() || 'Без названия';
  const statuses = { early: 'До вызова', unlisted: 'Вне списка', timeout: 'За лимитом', start: 'Старт', lap: 'Круг', paused: 'Пауза', finished: 'После финиша', late: 'Время вышло', short: 'Короткий круг' };
  const mode = value => raceRules.starts[value];
  const scoring = value => raceRules.scores[value || 'laps'];
  const pad = (n, width = 2) => String(n).padStart(width, '0');
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  let tab = 'races', offset = 0, filters = {}, rows = [], revision = 0;
  const races = new Map();
  if (location.protocol === 'file:') {
    for (const link of document.querySelectorAll('header a')) link.href = '../index.html';
  }
  $('timezone').textContent = 'Часовой пояс · ' + zone;

  function date(ms, precise = false) {
    const d = new Date(ms);
    const clock = [d.getHours(), d.getMinutes(), d.getSeconds()].map(n => pad(n)).join(':');
    return [pad(d.getDate()), pad(d.getMonth() + 1), d.getFullYear()].join('.') +
      ' ' + clock + (precise ? '.' + pad(d.getMilliseconds(), 3) : '');
  }

  function time(ms) {
    if (ms == null) return '—';
    ms = Math.max(0, Math.round(ms));
    return pad(Math.floor(ms / 60000)) + ':' + pad(Math.floor(ms / 1000) % 60) + '.' + pad(ms % 1000, 3);
  }

  function node(tag, text, cls) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  }

  function note(id, text, error = false) {
    $(id).textContent = text;
    $(id).classList.toggle('error', error);
  }

  function button(label, click, cls = 'link') {
    const el = node('button', label, cls);
    el.type = 'button';
    el.addEventListener('click', click);
    return el;
  }

  function table(titles, rows) {
    const wrap = node('div', null, 'table-wrap');
    const t = node('table');
    const head = t.createTHead().insertRow();
    for (const title of titles) head.append(node('th', title));
    const body = t.createTBody();
    for (const cells of rows) {
      const row = body.insertRow();
      for (const [index, value] of cells.entries()) {
        const cell = row.insertCell();
        cell.dataset.label = titles[index];
        cell.append(value ?? '—');
        if (typeof value === 'string' && value.length > 25) cell.title = value;
      }
    }
    wrap.append(t);
    return wrap;
  }

  function readFilters() {
    const values = {
      mode: $('mode').value, scoring: $('scoring').value, driver: $('driver').value.trim().toLowerCase(),
      name: $('raceName').value.trim().toLowerCase(),
    };
    if ($('from').value) values.from = new Date($('from').value + 'T00:00:00').getTime();
    if ($('to').value) {
      const end = new Date($('to').value + 'T00:00:00');
      values.until = end.setDate(end.getDate() + 1);
    }
    return values;
  }

  function metric(value, label) {
    const block = node('div', null, 'metric');
    block.append(node('strong', value), node('span', label));
    return block;
  }

  function winnerText(r) {
    if (!r.winner) return '—';
    const value = r.scoring === 'laps' ? r.winner_laps + ' кр.' : time(r.winner_ms);
    return r.winner + ' · ' + value;
  }

  function formatRules(r) {
    const wrap = node('div', mode(r.mode));
    wrap.append(node('small', scoring(r.scoring)));
    return wrap;
  }

  function render(data) {
    if (data.stats) {
      const s = data.stats;
      $('stats').replaceChildren(metric(s.races, 'Заездов'), metric(s.drivers, 'Чипов'),
        metric(s.passings, 'Проездов'), metric(s.laps, 'Кругов'), metric(time(s.best_ms), 'Лучший круг'));
    }
    const raceLink = r => {
      const wrap = node('div', null, 'race-link');
      const link = button(r.race_name, () => openRace(r.race_id));
      link.title = r.race_name + ' · ' + date(r.started_at);
      wrap.append(link, node('small', date(r.started_at)));
      return wrap;
    };
    if (!data.rows.length) {
      const empty = node('div', null, 'empty');
      const filtered = Object.values(filters).some(Boolean);
      empty.append(node('strong', filtered ? 'Ничего не найдено' : 'Здесь появятся результаты'),
        filtered ? 'Попробуйте изменить фильтры.' : 'Завершите гонку кнопкой «Конец гонки» в приложении.');
      $('rows').replaceChildren(empty);
    } else if (tab === 'races') {
      $('rows').replaceChildren(table(
        ['Заезд', 'Старт и зачёт', 'Время', 'Чипов', 'Проездов', 'Кругов', 'Лучший круг', 'Первое место'],
        data.rows.map(r => [raceLink(r), formatRules(r), time(r.elapsed_ms),
          r.drivers, r.passings, r.laps, node('span', time(r.best_ms), 'fast'), winnerText(r)])));
    } else if (tab === 'results') {
      $('rows').replaceChildren(table(
        ['Заезд', 'Место', 'Участник', 'Чип', 'Круги', 'Лучший', 'Средний', '3 подряд', 'Общее'],
        data.rows.map(r => [raceLink(r), r.position, r.driver, '#' + r.tid,
          r.laps, node('span', time(r.best_ms), 'fast'), time(r.avg_ms), time(r.best3_ms), time(r.total_ms)])));
    } else if (tab === 'drivers') {
      $('rows').replaceChildren(table(
        ['Участник', 'Чип', 'Заезды', 'Проезды', 'Круги', 'Лучший', 'Средний', 'Последний проезд'],
        data.rows.map(r => [button(r.driver, () => {
          $('driver').value = '#' + r.tid;
          tab = 'races'; apply();
        }), '#' + r.tid, r.races, r.passings, r.laps,
        node('span', time(r.best_ms), 'fast'), time(r.avg_ms), date(r.last_at)])));
    } else {
      $('rows').replaceChildren(table(
        ['Заезд', 'Время проезда', 'Участник', 'Чип', 'Зачёт', 'Круг', 'Время круга'],
        data.rows.map(r => [raceLink(r), date(r.at, true), r.driver, '#' + r.tid,
          statuses[r.status], r.lap_no || '—', time(r.lap_ms)])));
    }
    $('pages').hidden = rows.length <= 10 && pageSize === SIZE;
    $('range').textContent = rows.length ? (offset + 1) + '–' + (offset + data.rows.length) + ' из ' + rows.length : '0 строк';
    const last = Math.ceil(rows.length / pageSize);
    const current = offset / pageSize + 1;
    const links = $('pageLinks');
    links.replaceChildren();
    let previous = 0;
    for (let number = 1; number <= last; number++) {
      if (number !== 1 && number !== last && Math.abs(number - current) > 1) continue;
      if (number > previous + 1) links.append(node('small', '…'));
      const link = button(number, () => changePage((number - 1) * pageSize), '');
      if (number === current) link.setAttribute('aria-current', 'page');
      links.append(link);
      previous = number;
    }
    $('prev').disabled = !offset;
    $('next').disabled = !data.more;
    $('csv').disabled = !data.rows.length;
  }

  function validRace(race) {
    const integer = Number.isSafeInteger;
    const timestamp = t => integer(t) && t >= 0 && t <= 8640000000000000;
    const driver = r => integer(r.tid) && typeof r.name === 'string';
    return typeof race.id === 'string' && /^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(race.id)
      && (race.name == null || (typeof race.name === 'string' && race.name.length <= 120))
      && Object.keys(raceRules.starts).includes(race.mode)
      && (race.scoring === undefined || Object.keys(raceRules.scores).includes(race.scoring))
      && (race.grace_ms === undefined || (integer(race.grace_ms) && race.grace_ms >= 0))
      && (race.mode !== 'named' || (integer(race.interval_ms) && race.interval_ms > 0
        && Array.isArray(race.lineup) && race.lineup.length && race.lineup.every(driver)))
      && timestamp(race.started_at) && timestamp(race.ended_at)
      && [race.elapsed_ms, race.minimum_ms, race.limit_ms, race.start_decoder_ms].every(integer)
      && Array.isArray(race.pauses) && race.pauses.every(pair =>
        Array.isArray(pair) && pair.length === 2 && pair.every(timestamp))
      && Array.isArray(race.results) && race.results.every(r =>
        driver(r) && integer(r.laps) && integer(r.total_ms) && typeof r.finished === 'boolean')
      && Array.isArray(race.passings) && race.passings.length > 0 && race.passings.every(p =>
        driver(p) && timestamp(p.at) && integer(p.decoder_ms) && integer(p.minimum_ms)
        && Object.keys(statuses).includes(p.status)
        && (p.status === 'lap' ? integer(p.lap_ms) && p.lap_ms > 0 : p.lap_ms === null));
  }

  // Derive the protocol from the same raw snapshots for new, migrated and imported races.
  function prepare(race) {
    const byChip = new Map();
    race.passings.forEach((p, index) => {
      if (!byChip.has(p.tid)) byChip.set(p.tid, []);
      p.n = index + 1;
      p.lap_no = p.status === 'lap' ? byChip.get(p.tid).push(p.lap_ms) : p.status === 'start' ? 0 : null;
    });
    race.results.forEach((r, index) => {
      const laps = byChip.get(r.tid) || [];
      Object.assign(r, raceRules.metrics(laps));
      r.position = index + 1;
    });
    // The pre-scoring archive stores its official order, including its original time base.
    if (race.scoring) raceRules.rank(race.results, race.scoring);
  }

  function counters() {
    return {passings: 0, laps: 0, best_ms: null};
  }

  function count(summary, p) {
    summary.passings++;
    if (p.status === 'lap') {
      summary.laps++;
      summary.best_ms = Math.min(summary.best_ms ?? Infinity, p.lap_ms);
    }
  }

  function report(section) {
    const stats = {...counters(), races: 0};
    const chips = new Set();
    const drivers = new Map();
    let rows = [];
    const {from, until, mode, driver: query} = filters;
    for (const race of races.values()) {
      if (race.started_at < from || race.started_at >= until || (mode && mode !== race.mode)) continue;
      const rule = race.scoring || 'laps';
      if (filters.scoring && filters.scoring !== rule) continue;
      const name = raceName(race);
      if (filters.name && !name.toLowerCase().includes(filters.name)) continue;
      const base = {race_id: race.id, race_name: name, started_at: race.started_at, mode: race.mode, scoring: rule};
      const names = new Map(race.results.map(r => [r.tid, r.name]));
      const summary = counters();
      const matched = new Set();
      for (const p of race.passings) {
        const driver = names.get(p.tid) ?? p.name;
        if (query && !driver.toLowerCase().includes(query) && String(p.tid) !== query.replace(/^#/, '')) continue;
        chips.add(p.tid);
        matched.add(p.tid);
        count(stats, p);
        count(summary, p);
        if (section === 'passings') rows.push({...p, ...base, driver, signal_name: p.name});
        if (section === 'drivers') {
          const key = p.tid + ':' + driver;
          if (!drivers.has(key)) drivers.set(key, {
            ...counters(), tid: p.tid, driver, races: 0, sum: 0, first_at: p.at, last_at: p.at,
          });
          const d = drivers.get(key);
          if (d.race_id !== race.id) { d.races++; d.race_id = race.id; }
          d.first_at = Math.min(d.first_at, p.at);
          d.last_at = Math.max(d.last_at, p.at);
          d.sum += p.lap_ms || 0;
          count(d, p);
        }
      }
      if (!matched.size) continue;
      stats.races++;
      if (section === 'races') {
        const winners = race.results.filter(r => r.position === 1);
        const [winner] = winners;
        rows.push({...base, ...summary, elapsed_ms: race.elapsed_ms, limit_ms: race.limit_ms,
          drivers: matched.size, winner: winners.map(r => r.name).join(' / '), winner_laps: winner?.laps,
          winner_ms: rule === 'best3' ? winner?.best3_ms : rule === 'bestLap' ? winner?.best_ms : winner?.total_ms});
      } else if (section === 'results') {
        for (const r of race.results) if (matched.has(r.tid)) rows.push({...r, ...base, driver: r.name});
      }
    }
    if (section === 'drivers') {
      rows = Array.from(drivers.values()).sort((a,b) => b.last_at - a.last_at);
      for (const d of rows) d.avg_ms = d.laps ? Math.round(d.sum / d.laps) : null;
    }
    stats.drivers = chips.size;
    return {rows, stats};
  }

  function page(next, stats) {
    const last = Math.max(0, Math.ceil(rows.length / pageSize) - 1);
    offset = Math.min(last * pageSize, Math.max(0, next));
    render({stats, rows: rows.slice(offset, offset + pageSize), more: offset + pageSize < rows.length});
  }

  async function apply(refresh = false) {
    const current = ++revision;
    if (!refresh) filters = readFilters();
    document.querySelectorAll('[data-tab]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tab === tab)));
    if (!refresh) {
      $('csv').disabled = true;
      $('pages').hidden = true;
      $('rows').replaceChildren();
      $('stats').replaceChildren();
      note('notice', 'Открываем локальный архив…');
    }
    try {
      const data = await raceArchive.all();
      if (current !== revision) return;
      races.clear();
      for (const race of data.sort((a,b) => b.started_at - a.started_at)) {
        prepare(race);
        races.set(race.id, race);
      }
      const names = Array.from(new Set(data.map(raceName)));
      $('raceNames').replaceChildren(...names.map(name => new Option(name, name)));
      $('backup').disabled = !races.size;
      $('restore').disabled = false;
      const dataSet = report(tab);
      rows = dataSet.rows;
      page(refresh ? offset : 0, dataSet.stats);
      $('cleanup').disabled = !races.size;
      $('reports').disabled = !dataSet.stats.races;
      const hint = 'Нажмите название заезда, чтобы открыть протокол, переименовать или удалить заезд.';
      note('notice', tab === 'races' && rows.length ?
        hint + (filters.driver ? ' Первое место указано по всему заезду.' : '') : '');
      updateDialogs();
    } catch {
      if (current === revision) note('notice', 'Не удалось открыть архив. Проверьте доступ к хранилищу браузера.', true);
    }
  }

  $('filters').onsubmit = e => { e.preventDefault(); apply(); };
  $('clear').onclick = () => { $('filters').reset(); apply(); };
  function changePage(next) {
    page(next);
    const toolbar = document.querySelector('.toolbar');
    if (toolbar.getBoundingClientRect().top < 0) toolbar.scrollIntoView();
  }
  $('prev').onclick = () => changePage(offset - pageSize);
  $('next').onclick = () => changePage(offset + pageSize);
  $('pageSize').onchange = () => {
    pageSize = Number($('pageSize').value);
    changePage(0);
  };
  document.querySelectorAll('[data-tab]').forEach(b => {
    b.onclick = () => { tab = b.dataset.tab; apply(); };
  });

  function standings(results, live = false) {
    return table(['Место','Участник','Чип','Круги','Последний','Лучший','Средний','3 подряд','Общее','Статус'],
      results.map(r => [
        r.position, r.name, '#' + r.tid, r.laps, time(r.last_ms), node('span', time(r.best_ms), 'fast'),
        time(r.avg_ms), time(r.best3_ms), time(r.total_ms), r.timed_out ? 'Время вышло' : r.finished ? 'Финиш' : live ? (r.status === 'last-lap' ? 'Последний круг' : 'На трассе') : 'Стоп',
      ]));
  }

  // Live results are transient. Only committed records contribute to the archive totals.
  const liveRaces = new Map();

  function endLive(id) {
    liveRaces.get(id)?.panel.remove();
    liveRaces.delete(id);
    $('live').hidden = !liveRaces.size;
  }

  function tick() {
    const now = Date.now();
    for (const [id, {race, clock}] of liveRaces) {
      const age = Math.max(0, now - race.sampled);
      if (age > 20000) {
        endLive(id);
        continue;
      }
      clock.textContent = time(race.elapsed + (race.paused ? 0 : age));
    }
  }

  function renderLive(race) {
    let panel = liveRaces.get(race.id)?.panel;
    if (!panel) {
      panel = node('article', null, 'panel');
      $('live').append(panel);
    }
    panel.classList.toggle('paused', race.paused);
    const header = node('div', null, 'row');
    const heading = node('div', null, 'live-heading');
    heading.append(node('span', race.status, 'live-state'), node('h2', race.name),
      node('small', mode(race.mode) + ' · ' + scoring(race.scoring) + ' · ' + date(race.started_at) + ' · Проездов ' + race.passings));
    if (race.call) heading.append(node('p', race.call + (race.next ? ' · ' + race.next : ''), 'call'));
    const clock = node('div', null, 'live-clock');
    header.append(heading, clock);
    panel.replaceChildren(header, race.standings.length ?
      standings(race.standings, true) : node('p', 'Ожидание проездов…'));
    liveRaces.set(race.id, {panel, clock, race});
    $('live').hidden = false;
    tick();
  }

  const requestLive = () => window.raceArchive?.notify('request-live');
  if (window.raceArchive?.channel) {
    raceArchive.channel.addEventListener('message', ({data}) => {
      if (data?.type === 'archive-changed') {
        if (data.savedId) latestId = data.savedId;
        apply(true);
      }
      if (data?.type === 'end') endLive(data.id);
      if (data?.type === 'live') renderLive(data);
    });
    requestLive();
    setInterval(requestLive, 5000);
    setInterval(tick, 100);
  }
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
      requestLive();
      apply(true);
    }
  });

  function renderRace(race) {
    const start = date(race.started_at);
    $('runTitle').textContent = raceName(race) + ' · ' + start;
    const meta = node('div', null, 'meta');
    const paused = race.pauses.reduce((sum, [a,b]) => sum + b - a, 0);
    for (const [label, value] of [
      ['Старт', mode(race.mode)], ['Зачёт', scoring(race.scoring)], ['Лимит', race.limit_ms ? time(race.limit_ms) : 'Без лимита'],
      ['Время гонки', time(race.elapsed_ms)], ['На паузе', time(paused)],
      ['Мин. круг', time(race.minimum_ms)], ['Остановка', date(race.ended_at)],
    ]) {
      const pair = node('span', label + ' ');
      pair.append(node('strong', value));
      meta.append(pair);
    }
    if (race.grace_ms) meta.append(node('span', 'На последний круг ' + race.grace_ms / 1000 + ' с'));
    if (race.mode === 'named') {
      const lineup = race.lineup.map(d => d.name + ' #' + d.tid).join(' → ');
      meta.append(node('p', 'Вызов каждые ' + race.interval_ms / 1000 + ' с · ' + lineup, 'lineup'));
    }
    const order = standings(race.results);
    const tools = node('div', null, 'row run-tools');
    const select = node('select');
    select.id = 'driverSelector';
    select.setAttribute('aria-label', 'Проезды участника');
    select.add(new Option('Все участники', ''));
    const drivers = new Map(race.passings.map(p => [p.tid, p.name]));
    for (const entry of race.results) drivers.set(entry.tid, entry.name);
    for (const [tid, name] of drivers) select.add(new Option(name + ' · #' + tid, tid));
    const holder = node('div');
    const controls = node('div', null, 'row');
    controls.append(select, button('CSV заезда', () => saveCSV('passings',
      race.passings.map(p => ({...p, race_id: race.id, race_name: raceName(races.get(race.id) || race), started_at: race.started_at,
        mode: race.mode, scoring: race.scoring || 'laps',
        driver: drivers.get(p.tid), signal_name: p.name}))), ''));
    tools.append(node('h3', 'Проезды'), controls);
    function draw(skip = 0) {
      const rows = race.passings.filter(p => !select.value || p.tid === Number(select.value));
      holder.replaceChildren(table(['№','Время проезда','Участник при проезде','Чип','Декодер','Зачёт','Круг','Время круга'],
        rows.slice(skip, skip + SIZE).map(p => [
          p.n, date(p.at, true), p.name, '#' + p.tid, time(p.decoder_ms), statuses[p.status], p.lap_no || '—', time(p.lap_ms),
        ])));
      if (rows.length <= SIZE) return;
      const nav = node('div', null, 'row pager');
      const prev = button('← Назад', () => draw(skip - SIZE), '');
      const next = button('Далее →', () => draw(skip + SIZE), '');
      prev.disabled = skip === 0;
      next.disabled = skip + SIZE >= rows.length;
      nav.append(prev, (skip+1) + '–' + Math.min(skip + SIZE, rows.length) + ' из ' + rows.length, next);
      holder.append(nav);
    }
    select.onchange = () => draw();
    draw();
    $('run').replaceChildren(meta, node('h3', 'Итоговый протокол'), order, tools, holder);
  }

  function openRace(id) {
    if (!races.has(id)) return;
    detailId = id;
    renderRace(races.get(id));
    $('detail').showModal();
    $('detail').scrollTop = 0;
  }
  $('close').onclick = () => $('detail').close();
  $('detail').onclose = () => {
    detailId = null;
    $('run').replaceChildren();
  };

  function updateDialogs() {
    // Keep an open protocol on its current driver and page when another race finishes.
    const selected = races.get(detailId);
    if ($('detail').open) {
      if (!selected) $('detail').close();
      else $('runTitle').textContent = raceName(selected) + ' · ' + date(selected.started_at);
    }
    const latest = races.get(latestId);
    $('latest').hidden = !latest;
    if (latest) {
      $('latest').replaceChildren('Сохранён заезд ',
        button(raceName(latest) + ' · ' + date(latest.started_at), () => openRace(latest.id)),
        button('Скрыть', () => { latestId = null; $('latest').hidden = true; }, 'dismiss'));
    }
    if ($('reportDialog').open) showReport();
  }

  let editing;
  $('rename').onclick = () => {
    editing = races.get(detailId);
    $('newName').value = editing.name || '';
    $('renameDate').textContent = 'Будет изменён только заезд от ' + date(editing.started_at) + '.';
    note('renameError', '');
    $('renameDialog').showModal();
    $('newName').select();
  };
  $('cancelRename').onclick = () => $('renameDialog').close();
  $('renameForm').onsubmit = async e => {
    e.preventDefault();
    if ($('saveName').disabled) return;
    $('saveName').disabled = true;
    try {
      await raceArchive.rename(editing, $('newName').value);
      $('renameDialog').close();
      await apply(true);
    } catch (error) {
      note('renameError', error.message, true);
    } finally { $('saveName').disabled = false; }
  };

  let selection = [];
  function previewDelete(items) {
    selection = items;
    $('confirmDelete').disabled = $('saveSelection').disabled = !items.length;
    $('confirmDelete').textContent = items.length ? 'Удалить (' + items.length + ')' : 'Удалить';
    const passes = items.reduce((sum, race) => sum + race.passings.length, 0);
    const first = items[items.length - 1];
    const preview = items.length === 1 ? raceName(first) + ' · ' + date(first.started_at)
      : items.length ? 'Заездов — ' + items.length + ' · ' + date(first.started_at) + ' — ' + date(items[0].started_at)
      : $('cutoff').value ? 'До этой даты заездов нет.' : 'Выберите дату для подсчёта заездов.';
    $('deletePreview').textContent = preview + (items.length ? ' · Проездов ' + passes : '');
    note('deleteError', '');
  }

  function askDelete(single) {
    $('deleteHeading').textContent = single ? 'Удалить заезд?' : 'Удалить старые заезды';
    $('cutoffField').hidden = single;
    $('cutoff').value = '';
    previewDelete(single ? [races.get(detailId)] : []);
    $('deleteDialog').showModal();
  }
  $('deleteOne').onclick = () => askDelete(true);
  $('cleanup').onclick = () => askDelete(false);
  $('cutoff').oninput = () => {
    const before = new Date($('cutoff').value + 'T00:00:00').getTime();
    previewDelete(Array.from(races.values()).filter(r => r.started_at < before));
  };
  $('cancelDelete').onclick = () => $('deleteDialog').close();
  $('deleteDialog').onclose = () => { selection = []; };
  $('saveSelection').onclick = async () => {
    // Download the stored snapshots without the extra fields derived for display.
    const selected = new Set(selection.map(r => r.id));
    try {
      const originals = (await raceArchive.all()).filter(r => selected.has(r.id));
      if (originals.length !== selected.size) throw new Error();
      raceArchive.download(originals);
    } catch {
      note('deleteError', 'Не удалось получить все записи. Откройте окно заново.', true);
    }
  };
  $('confirmDelete').onclick = async () => {
    if (!selection.length || $('confirmDelete').disabled) return;
    const count = selection.length;
    $('confirmDelete').disabled = $('cutoff').disabled = true;
    try {
      await raceArchive.remove(selection);
      $('deleteDialog').close();
      note('backupStatus', 'Удалено заездов — ' + count + '.');
      await apply(true);
    } catch (error) {
      note('deleteError', error.message, true);
      await apply(true);
    } finally { $('cutoff').disabled = false; }
  };

  // Quote separators and disarm spreadsheet formulas.
  function csvField(value) {
    if (value == null) return '';
    const s = String(value);
    const prefix = typeof value === 'string' && /^[\s\u0000-\u001f]*[=+\-@＝＋－＠]/u.test(s) ? "'" : '';
    return '"' + prefix + s.replaceAll('"', '""') + '"';
  }
  const specs = {
    races: ['race_id','race_name','started_at','mode','scoring','limit_ms','elapsed_ms','drivers','passings','laps','best_ms','winner','winner_laps','winner_ms'],
    results: ['race_id','race_name','started_at','mode','scoring','position','tid','driver','laps','best_ms','avg_ms','best3_ms','best3_from','best3_to','last_ms','total_ms','finished','timed_out'],
    drivers: ['tid','driver','races','passings','laps','best_ms','avg_ms','first_at','last_at'],
    passings: ['race_id','race_name','started_at','mode','scoring','n','at','decoder_ms','tid','driver','signal_name','status','lap_no','lap_ms','minimum_ms'],
  };
  function saveCSV(section, data, keys = specs[section]) {
    const blob = new Blob(['\uFEFF', keys.join(','), '\r\n', ...data.map(row =>
      keys.map(k => csvField((k.endsWith('_at') || k === 'at') ? new Date(row[k]).toISOString() : row[k])).join(',') + '\r\n'
    )], { type: 'text/csv;charset=utf-8' });
    const a = node('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'virage-' + section + '-' + new Date().toISOString().slice(0, 10) + '.csv';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  function reportValue(key, value) {
    if (key.endsWith('_ms')) return time(value);
    if (key.endsWith('_at')) return date(value);
    if (key === 'tid') return '#' + value;
    if (key === 'mode') return mode(value);
    if (key === 'scoring') return scoring(value);
    return value;
  }

  function showReport() {
    const kind = $('reportKind').value;
    const source = report(kind === 'groups' ? 'races' : 'results');
    const result = buildRaceReport(kind, source.rows);
    const keys = Object.keys(result.columns);
    const caption = ['Заездов ' + source.stats.races];
    if (filters.name) caption.push('Название «' + filters.name + '»');
    if (filters.from != null) caption.push('С ' + date(filters.from).split(' ')[0]);
    if (filters.until != null) caption.push('По ' + date(filters.until - 1).split(' ')[0]);
    if (filters.mode) caption.push('Старт · ' + mode(filters.mode));
    if (filters.scoring) caption.push('Зачёт · ' + scoring(filters.scoring));
    if (filters.driver) caption.push('Участник «' + filters.driver + '»');
    $('reportHeading').textContent = $('reportKind').selectedOptions[0].textContent;
    $('reportBody').replaceChildren(node('p', caption.join(' · ')), node('p', result.description, 'muted'),
      result.rows.length ? table(Object.values(result.columns),
        result.rows.map(r => keys.map(k => reportValue(k, r[k])))) :
        node('div', 'Нет данных для этого отчёта.', 'empty'));
    $('reportCSV').disabled = $('printReport').disabled = !result.rows.length;
    $('reportCSV').onclick = () => saveCSV(kind, result.rows, keys);
  }

  $('reports').onclick = () => {
    showReport();
    $('reportDialog').showModal();
    $('reportDialog').scrollTop = 0;
  };
  $('reportKind').onchange = showReport;
  $('printReport').onclick = () => window.print();
  $('closeReport').onclick = () => $('reportDialog').close();
  $('csv').onclick = () => saveCSV(tab, rows);
  $('backup').onclick = async () => {
    try { raceArchive.download(await raceArchive.all()); }
    catch { note('backupStatus', 'Не удалось прочитать архив.', true); }
  };
  $('restore').onclick = () => $('file').click();
  $('file').onchange = async () => {
    const [file] = $('file').files;
    if (!file) return;
    $('file').value = '';
    $('restore').disabled = true;
    try {
      const data = JSON.parse(await file.text());
      if (data?.format !== 'virage-race-v1' || !Array.isArray(data.races) || !data.races.every(validRace)) {
        throw new Error('Invalid archive');
      }
      const added = await raceArchive.merge(data.races);
      note('backupStatus', 'Добавлено заездов — ' + added + '. Уже были в архиве — ' + (data.races.length - added) + '.');
      $('filters').reset();
      tab = 'races';
      apply();
    } catch {
      note('backupStatus', 'Импорт не выполнен. Проверьте файл архива и свободное место.', true);
    } finally { $('restore').disabled = false; }
  };
  apply();
})();
