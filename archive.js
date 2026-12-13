// Only a finish (or the explicit retry button) starts a network request.
// Timing, registration, reports and race reset never await the archive.
window.raceArchive = (() => {
  const idLabel = document.getElementById('browserId');
  const status = document.getElementById('archiveStatus');
  const retry = document.getElementById('archiveRetry');
  const api = typeof VIRAGE_API === 'string' && VIRAGE_API;
  const memory = new Map();
  let racing = false, sending = false, pending = 0;
  let db, browser, waitingFinish;

  function randomHex(bytes) {
    return Array.from(crypto.getRandomValues(new Uint8Array(bytes)), b => b.toString(16).padStart(2, '0')).join('');
  }

  function uuid() {
    if (crypto.randomUUID) return crypto.randomUUID();
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
      const n = parseInt(randomHex(1), 16);
      return (c === 'x' ? n : (n & 3) | 8).toString(16);
    });
  }

  function show(message = '') {
    const warning = !db || memory.size > 0;
    const label = warning ? 'Временное хранение до закрытия вкладки. ' : '';
    status.textContent = label + (message || (pending ? 'Ожидают отправки — ' + pending :
      api ? 'Заезд отправляется на сервер по кнопке «Конец гонки»' : 'Локальный режим'));
    status.classList.toggle('warning', warning || !!pending);
    retry.hidden = !api || !pending || sending || racing;
  }

  function open() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open('virage-race-archive', 1);
      request.onupgradeneeded = () => {
        const database = request.result;
        database.createObjectStore('settings');
        database.createObjectStore('outbox', { keyPath: 'id' }).createIndex('byEnd', 'ended_at');
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error('Browser storage unavailable'));
    });
  }

  function transaction(name, mode, callback) {
    return new Promise((resolve, reject) => {
      const tx = db.transaction(name, mode);
      const result = callback(tx.objectStore(name));
      tx.oncomplete = () => resolve(result?.result);
      tx.onabort = () => reject(tx.error);
    });
  }

  async function init() {
    const fresh = { id: uuid(), key: randomHex(32) };
    try {
      db = await open();
      // Creating the identity in one transaction also covers simultaneous first tabs.
      await transaction('settings', 'readwrite', store => {
        const read = store.get('browser');
        read.onsuccess = () => {
          browser = read.result || fresh;
          if (!read.result) store.put(browser, 'browser');
        };
      });
      pending = await transaction('outbox', 'readonly', store => store.count());
    } catch {
      db = null;
      browser = fresh;
      try {
        const storageKey = 'vrFallbackBrowser';
        browser = JSON.parse(localStorage.getItem(storageKey)) || fresh;
        localStorage.setItem(storageKey, JSON.stringify(browser));
      } catch { /* An in-memory identity still allows this tab to time and upload. */ }
    }
    idLabel.textContent = browser.id;
    show();
  }

  const ready = init();
  function setRacing(value) {
    racing = value;
    retry.hidden = !api || !pending || sending || racing;
  }

  async function send(newest) {
    if (racing || !api) return;
    // A second short race may end before a cold server has acknowledged the first.
    if (sending) {
      if (newest) waitingFinish = newest;
      return;
    }
    sending = true;
    show('Сохраняем результаты…');
    let message;
    try {
      // Include older, unacknowledged finishes in the same POST. Never poll.
      const batch = new Map();
      if (newest) batch.set(newest.id, newest);
      for (const [id, race] of memory) batch.set(id, race);
      if (db) {
        try {
          const older = await transaction('outbox', 'readonly', store => store.index('byEnd').getAll(null, 20));
          for (const race of older) batch.set(race.id, race);
        } catch (err) {
          if (!batch.size) throw err;
        }
      }
      if (!batch.size) { pending = 0; return; }
      if (racing || navigator.onLine === false) return;
      const races = [];
      let bytes = 0;
      for (const race of batch.values()) {
        const size = new Blob([JSON.stringify(race)]).size;
        if (races.length >= 20 || (races.length && bytes + size > 6000000)) break;
        bytes += size;
        races.push(race);
      }
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 60000);
      try {
        const response = await fetch(api + '/races', {
          method: 'POST', credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer',
          headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
          body: JSON.stringify({ version: 1, browser_id: browser.id, write_key: browser.key, races }),
        });
        if (!response.ok) {
          message = 'Отправка не подтверждена (HTTP ' + response.status + '). В очереди — ' + pending;
          return;
        }
        const {saved} = await response.json();
        if (!Array.isArray(saved) || !races.every(r => saved.includes(r.id))) throw new Error('Missing receipt');
        if (db) {
          pending = await transaction('outbox', 'readwrite', store => {
            for (const race of races) store.delete(race.id);
            return store.count();
          });
        } else pending = 0;
        for (const race of races) memory.delete(race.id);
        pending += memory.size;
        if (!pending) message = 'Результаты сохранены';
      } finally { clearTimeout(timer); }
    } catch {
      message = 'Нет подтверждения. Ожидают отправки — ' + pending;
    } finally {
      sending = false;
      show(message);
      if (waitingFinish) {
        const next = waitingFinish;
        waitingFinish = null;
        if (pending) send(next);
      }
    }
  }

  async function finish(race) {
    setRacing(false);
    if (!race.passings.length || !api) return;
    race.id = uuid();
    await ready;
    try {
      pending = await transaction('outbox', 'readwrite', store => {
        store.put(race);
        return store.count();
      }) + memory.size;
    } catch {
      memory.set(race.id, race);
      pending++;
    }
    show();
    await send(race);
  }

  retry.addEventListener('click', () => send());
  return {setRacing, finish};
})();
