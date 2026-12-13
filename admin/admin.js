(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const SIZE = 30;
  const statuses = { start: 'Старт', lap: 'Круг', paused: 'Пауза', finished: 'После финиша', late: 'Время вышло', short: 'Короткий круг' };
  const mode = value => value === 'staggered' ? 'Раздельный' : 'Массовый';
  const pad = (n, width = 2) => String(n).padStart(width, '0');
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  let token, timer, tab = 'races', offset = 0, cursor, filters = {}, revision = 0;
  let session = 0, downloading = false;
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

  function logout(message) {
    clearTimeout(timer);
    session++;
    revision++;
    token = null;
    cursor = undefined;
    offset = 0;
    tab = 'races';
    filters = {};
    downloading = false;
    $('detail').close();
    $('dashboard').hidden = $('logout').hidden = true;
    $('gate').hidden = $('back').hidden = false;
    for (const id of ['run', 'stats', 'rows', 'range', 'notice']) $(id).replaceChildren();
    $('runTitle').textContent = 'Результаты';
    $('filters').reset();
    $('password').value = '';
    note('loginMessage', message || '');
  }

  async function api(action, body, bearer = token) {
    const generation = session;
    const headers = {'Content-Type': 'application/json'};
    if (bearer) headers.Authorization = 'Bearer ' + bearer;
    const controller = new AbortController();
    const cancel = setTimeout(() => controller.abort(), 60000);
    try {
      const response = await fetch(VIRAGE_API + '/admin/' + action, {
        method: 'POST', headers, body: JSON.stringify(body), signal: controller.signal,
        credentials: 'omit', cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer',
      });
      if (response.status === 401 && action === 'login') throw new Error('Неверный пароль.');
      if (response.status === 401 && bearer === token) logout('Сессия истекла. Войдите снова.');
      if (response.status === 429) throw new Error('Слишком много попыток. Повторите через минуту.');
      if (response.status === 400) throw new Error('Проверьте даты и ID браузера.');
      if (!response.ok) throw new Error('Сервер недоступен. Повторите позже.');
      const data = await response.json();
      if (session !== generation) throw new Error('Сеанс закрыт.');
      return data;
    } catch (e) {
      if (e.name === 'AbortError' || e instanceof TypeError) throw new Error('Нет связи с сервером. Повторите позже.');
      throw e;
    } finally { clearTimeout(cancel); }
  }

  $('login').addEventListener('submit', async e => {
    e.preventDefault();
    if (!VIRAGE_API || !$('password').value) return;
    $('enter').disabled = true;
    note('loginMessage', 'Проверяем пароль…');
    const request = api('login', {password: $('password').value});
    $('password').value = '';
    try {
      const result = await request;
      token = result.token;
      timer = setTimeout(() => logout('Сессия истекла. Войдите снова.'), result.valid_ms);
      $('gate').hidden = $('back').hidden = true;
      $('dashboard').hidden = $('logout').hidden = false;
      note('loginMessage', '');
      load();
    } catch (err) {
      note('loginMessage', err.message, true);
      $('password').focus();
    } finally { $('enter').disabled = false; }
  });
  $('logout').onclick = () => {
    api('logout', {}).catch(() => {});
    logout();
  };
  window.addEventListener('pagehide', () => logout());

  function readFilters() {
    const values = {
      mode: $('mode').value, browser: $('browser').value.trim(), driver: $('driver').value.trim(),
    };
    if ($('from').value) values.from = new Date($('from').value + 'T00:00:00').getTime();
    if ($('to').value) {
      const end = new Date($('to').value + 'T00:00:00');
      values.until = end.setDate(end.getDate() + 1);
    }
    return values;
  }

  function browserLink(id) {
    const link = button(id.slice(0, 8) + '…', () => {
      $('browser').value = id;
      apply();
    }, 'link mono');
    link.title = 'Показать только этот браузер · ' + id;
    return link;
  }

  function metric(value, label) {
    const block = node('div', null, 'metric');
    block.append(node('strong', value), node('span', label));
    return block;
  }

  function render(data) {
    if (data.stats) {
      const s = data.stats;
      $('stats').replaceChildren(metric(s.races, 'Заездов'), metric(s.browsers, 'Браузеров'),
        metric(s.passings, 'Проездов'), metric(s.laps, 'Кругов'), metric(time(s.best_ms), 'Лучший круг'));
    }
    const raceLink = r => button(date(r.started_at), () => openRace(r.race_id));
    if (!data.rows.length) {
      const empty = node('div', null, 'empty');
      const filtered = Object.values(filters).some(Boolean);
      empty.append(node('strong', filtered ? 'Ничего не найдено' : 'Здесь появятся результаты'),
        filtered ? 'Попробуйте изменить фильтры.' : 'Завершите гонку кнопкой «Конец гонки» в приложении.');
      $('rows').replaceChildren(empty);
    } else if (tab === 'races') {
      $('rows').replaceChildren(table(
        ['Старт', 'Браузер', 'Режим', 'Время', 'Чипов', 'Проездов', 'Лучший круг', 'Первое место'],
        data.rows.map(r => [raceLink(r), browserLink(r.browser_id), mode(r.mode), time(r.elapsed_ms),
          r.drivers, r.passings, node('span', time(r.best_ms), 'fast'), r.winner ? r.winner + ' · ' + r.winner_laps : '—'])));
    } else if (tab === 'results') {
      $('rows').replaceChildren(table(
        ['Заезд', 'Браузер', 'Место', 'Участник', 'Чип', 'Круги', 'Лучший', 'Средний', '3 подряд', 'Общее'],
        data.rows.map(r => [raceLink(r), browserLink(r.browser_id), r.position, r.driver, '#' + r.tid,
          r.laps, node('span', time(r.best_ms), 'fast'), time(r.avg_ms), time(r.best3_ms), time(r.total_ms)])));
    } else if (tab === 'drivers') {
      $('rows').replaceChildren(table(
        ['Участник', 'Чип', 'Браузер', 'Заезды', 'Проезды', 'Круги', 'Лучший', 'Средний', 'Последний проезд'],
        data.rows.map(r => [button(r.driver, () => {
          $('driver').value = '#' + r.tid;
          $('browser').value = r.browser_id;
          tab = 'races'; apply();
        }), '#' + r.tid, browserLink(r.browser_id), r.races, r.passings, r.laps,
        node('span', time(r.best_ms), 'fast'), time(r.avg_ms), date(r.last_at)])));
    } else {
      $('rows').replaceChildren(table(
        ['Заезд', 'Время проезда', 'Браузер', 'Участник', 'Чип', 'Зачёт', 'Круг', 'Время круга'],
        data.rows.map(r => [raceLink(r), date(r.at, true), browserLink(r.browser_id), r.driver, '#' + r.tid,
          statuses[r.status], r.lap_no || '—', time(r.lap_ms)])));
    }
    $('pages').hidden = !offset && !data.more;
    $('range').textContent = (offset + 1) + '–' + (offset + data.rows.length);
    $('prev').disabled = !offset;
    $('next').disabled = !data.more;
    $('csv').disabled = !data.rows.length || downloading;
  }

  async function load(next = 0) {
    const current = ++revision;
    offset = next;
    if (!offset) {
      cursor = undefined;
      $('stats').replaceChildren();
    }
    document.querySelectorAll('[data-tab]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tab === tab)));
    $('csv').disabled = true;
    $('pages').hidden = true;
    $('rows').replaceChildren();
    note('notice', 'Загружаем…');
    try {
      const data = await api('report', {...filters, tab, offset, limit: SIZE, cursor});
      if (current !== revision) return;
      cursor = data.cursor;
      render(data);
      note('notice', tab === 'races' && filters.driver ? 'Показаны проезды выбранного участника. Первое место указано по всему заезду.' : '');
    } catch (err) { if (current === revision) note('notice', err.message, true); }
  }

  function apply() {
    filters = readFilters();
    load();
  }
  $('filters').onsubmit = e => { e.preventDefault(); apply(); };
  $('clear').onclick = () => { $('filters').reset(); apply(); };
  $('prev').onclick = () => load(Math.max(0, offset - SIZE));
  $('next').onclick = () => load(offset + SIZE);
  document.querySelectorAll('[data-tab]').forEach(b => {
    b.onclick = () => { tab = b.dataset.tab; apply(); };
  });

  function renderRace(race) {
    const start = date(race.started_at);
    $('runTitle').textContent = 'Заезд · ' + start;
    const meta = node('div', null, 'meta');
    const paused = race.pauses.reduce((sum, [a,b]) => sum + b - a, 0);
    for (const [label, value] of [
      ['Старт', mode(race.mode)], ['Лимит', race.limit_ms ? time(race.limit_ms) : 'Без лимита'],
      ['Время гонки', time(race.elapsed_ms)], ['На паузе', time(paused)],
      ['Мин. круг', time(race.minimum_ms)], ['Остановка', date(race.ended_at)],
      ['На сервере', date(race.received_at)], ['ID браузера', race.browser_id],
    ]) {
      const pair = node('span', label + ' ');
      pair.append(node('strong', value, label === 'ID браузера' ? 'id' : ''));
      meta.append(pair);
    }
    const order = table(['Место','Участник','Чип','Круги','Последний','Лучший','Средний','3 подряд','Общее','Статус'],
      race.results.map(r => [
        r.position, r.name, '#' + r.tid, r.laps, time(r.last_ms), node('span', time(r.best_ms), 'fast'),
        time(r.avg_ms), time(r.best3_ms), time(r.total_ms), r.finished ? 'Финиш' : 'Стоп',
      ]));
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
      race.passings.map(p => ({...p, race_id: race.id, started_at: race.started_at,
        mode: race.mode, browser_id: race.browser_id, driver: drivers.get(p.tid), signal_name: p.name}))), ''));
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

  let requestId = 0;
  async function openRace(id) {
    const number = ++requestId;
    $('runTitle').textContent = 'Заезд';
    $('run').textContent = 'Загружаем…';
    $('detail').showModal();
    $('detail').scrollTop = 0;
    try {
      const race = await api('race', {race_id: id});
      if (number === requestId && $('detail').open) renderRace(race);
    } catch (err) {
      if (number === requestId && $('detail').open) $('run').textContent = err.message;
    }
  }
  $('close').onclick = () => $('detail').close();
  $('detail').onclose = () => $('run').replaceChildren();

  // CSV values come from anonymous browsers. Quote separators and disarm spreadsheet formulas.
  function csvField(value) {
    if (value == null) return '';
    const s = String(value);
    const prefix = typeof value === 'string' && /^[\s\u0000-\u001f]*[=+\-@＝＋－＠]/u.test(s) ? "'" : '';
    return '"' + prefix + s.replaceAll('"', '""') + '"';
  }
  const specs = {
    races: ['race_id','browser_id','started_at','mode','limit_ms','elapsed_ms','drivers','passings','laps','best_ms','winner','winner_laps'],
    results: ['race_id','browser_id','started_at','mode','position','tid','driver','laps','best_ms','avg_ms','best3_ms','last_ms','total_ms','finished'],
    drivers: ['browser_id','tid','driver','races','passings','laps','best_ms','avg_ms','first_at','last_at'],
    passings: ['race_id','browser_id','started_at','mode','n','at','decoder_ms','tid','driver','signal_name','status','lap_no','lap_ms','minimum_ms'],
  };
  function saveCSV(section, data) {
    const keys = specs[section];
    const blob = new Blob(['\uFEFF', keys.join(','), '\r\n', ...data.map(row =>
      keys.map(k => csvField((k.endsWith('_at') || k === 'at') ? new Date(row[k]).toISOString() : row[k])).join(',') + '\r\n'
    )], { type: 'text/csv;charset=utf-8' });
    const a = node('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'virage-' + section + '-' + new Date().toISOString().slice(0, 10) + '.csv';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  $('csv').onclick = async () => {
    const current = revision;
    const section = tab;
    const rows = [];
    downloading = $('csv').disabled = true;
    try {
      let more = true;
      while (more) {
        note('notice', 'Готовим CSV · строк ' + rows.length);
        const result = await api('report', {...filters, tab: section, offset: rows.length, cursor, limit: 1000});
        if (revision !== current) return;
        rows.push(...result.rows);
        more = result.more;
      }
      saveCSV(section, rows);
      note('notice', 'В CSV выгружено строк · ' + rows.length);
    } catch (err) {
      if (revision === current) note('notice', err.message, true);
    } finally {
      downloading = false;
      $('csv').disabled = !$('rows').querySelector('table');
    }
  };
  if (VIRAGE_API) {
    $('password').disabled = $('enter').disabled = false;
    $('password').focus();
  } else {
    note('loginMessage', 'Вход доступен только на сайте Virage Race и на локальном стенде.', true);
  }
})();
