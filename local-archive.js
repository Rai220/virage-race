// The timing page and the archive share one database per origin and browser profile.
window.raceArchive = (() => {
  'use strict';
  const status = document.getElementById('archiveStatus');
  const fallback = document.getElementById('savePending');
  const unsaved = [];
  let blocked = false;
  let channel;
  try {
    channel = new BroadcastChannel('virage-race-updates');
  } catch { /* Keep timing and storage available when cross-tab messaging is blocked. */ }

  function notify(type, fields = {}) {
    try { channel?.postMessage({type, ...fields}); }
    catch { /* An unavailable viewer must never interrupt timing. */ }
  }

  function show(text, warning = false) {
    if (!status) return;
    status.textContent = text;
    status.classList.toggle('warning', warning);
  }

  const ready = new Promise((resolve, reject) => {
    const request = indexedDB.open('virage-race-archive', 2);
    request.onupgradeneeded = () => {
      const db = request.result;
      // Rename the old queue atomically. Its records already contain complete race snapshots.
      if (db.objectStoreNames.contains('outbox')) {
        request.transaction.objectStore('outbox').name = 'races';
      } else {
        db.createObjectStore('races', {keyPath: 'id'});
      }
    };
    request.onblocked = () => {
      blocked = true;
      const message = 'Закройте вкладки прежней версии, чтобы открыть локальный архив.';
      if (status) show(message, true);
      else document.getElementById('notice').textContent = message;
      if (unsaved.length) warnUnsaved();
    };
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const db = request.result;
      db.onversionchange = () => db.close();
      blocked = false;
      resolve(db);
    };
  });

  ready.then(() => show('Заезды сохраняются только в этом браузере.'),
    () => show('Локальный архив недоступен. Сохраните результаты в файл после гонки.', true));

  async function transaction(mode, run) {
    const db = await ready;
    return new Promise((resolve, reject) => {
      const tx = db.transaction('races', mode);
      tx.onabort = () => reject(tx.error);
      try {
        const result = run(tx.objectStore('races'));
        tx.oncomplete = () => resolve(result?.result);
      } catch (err) {
        tx.abort();
        reject(err);
      }
    });
  }

  function download(races) {
    const blob = new Blob([JSON.stringify({format: 'virage-race-v1', races})], {type: 'application/json'});
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'virage-races-' + new Date().toISOString().slice(0, 10) + '.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  function raceId() {
    if (crypto.randomUUID) return crypto.randomUUID();
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
    return [hex.slice(0,8), hex.slice(8,12), hex.slice(12,16), hex.slice(16,20), hex.slice(20)].join('-');
  }

  function warnUnsaved() {
    const hint = blocked ? 'Закройте вкладки прежней версии. ' : '';
    show(hint + 'Вне архива — ' + unsaved.length + '. Скачайте их до закрытия вкладки.', true);
    fallback.hidden = false;
  }

  async function finish(race) {
    if (!race.passings.length) return;
    race.id ??= raceId();
    unsaved.push(race);
    if (blocked) warnUnsaved();
    else show('Сохраняем заезд в браузере…');
    try {
      await transaction('readwrite', store => store.add(race));
      notify('archive-changed', {savedId: race.id});
      unsaved.splice(unsaved.indexOf(race), 1);
      if (!unsaved.length) {
        fallback.hidden = true;
        show('Заезд сохранён в этом браузере.');
      } else if (!fallback.hidden) {
        warnUnsaved();
      }
    } catch {
      // Keep every failed finish available even if the operator resets the race.
      warnUnsaved();
    }
  }

  if (fallback) fallback.onclick = () => download(unsaved);

  function all() {
    return transaction('readonly', store => store.getAll());
  }

  async function merge(races) {
    let added = 0;
    const unique = new Map(races.map(r => [r.id, r]));
    await transaction('readwrite', store => {
      for (const race of unique.values()) {
        const check = store.getKey(race.id);
        check.onsuccess = () => {
          if (check.result === undefined) {
            store.add(race);
            added++;
          }
        };
      }
    });
    if (added) notify('archive-changed');
    return added;
  }

  // Re-read in the same transaction as the edit. Never resurrect a deleted race
  // or silently overwrite a rename made in a different tab.
  async function change(records, newName) {
    let conflict = false;
    try {
      await transaction('readwrite', store => {
        for (const entry of records) {
          const read = store.get(entry.id);
          read.onsuccess = () => {
            const current = read.result;
            if (!current || current.started_at !== entry.started_at || current.name !== entry.name) {
              conflict = true;
              store.transaction.abort();
              return;
            }
            if (newName === null) store.delete(entry.id);
            else store.put({...current, name: newName});
          };
        }
      });
    } catch (error) {
      if (conflict) throw new Error('Архив изменился в другой вкладке. Проверьте выбор ещё раз.');
      throw error;
    }
    notify('archive-changed');
  }

  function rename(race, name) {
    const value = name.trim();
    if (!value || value.length > 120) throw new Error('Введите название от 1 до 120 символов.');
    return change([race], value);
  }

  return {finish, all, download, merge, raceId, channel, notify, rename,
    remove: records => change(records, null)};
})();
