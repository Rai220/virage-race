// Local copies must never send test results or passwords to production.
const VIRAGE_API = (() => {
  if (['krestnikov.org', 'rai220.github.io'].includes(location.hostname)) {
    if (location.protocol !== 'https:') {
      location.replace('https://krestnikov.org' + location.pathname + location.search + location.hash);
      return null;
    }
    return 'https://rai220--virage-race.eu-west.modal.run/api/v1';
  }
  if (['localhost', '127.0.0.1'].includes(location.hostname) && location.port === '8791') {
    return '/api/v1';
  }
  return null;
})();
