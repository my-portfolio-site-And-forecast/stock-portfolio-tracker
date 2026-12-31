// Minimal service worker so the site can be installed as an app.
// Network first for everything; the cached copy of the page is only used when offline.
const CACHE = 'portfolio-v1';
self.addEventListener('install', e => { self.skipWaiting(); });
self.addEventListener('activate', e => { e.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET' || new URL(req.url).origin !== self.location.origin) return;
  // GitHub Pages lets browsers reuse the page for 10 minutes; always ask for the current one so updates show at once.
  e.respondWith((req.mode === 'navigate' ? fetch(req, {cache: 'no-cache'}) : fetch(req)).then(res => {
    const copy = res.clone();
    caches.open(CACHE).then(c => c.put(req, copy)).catch(() => {});
    return res;
  }).catch(() => caches.match(req)));
});
