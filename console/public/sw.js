/* 只缓存同源静态资源；/api 永不进缓存，会话票和配置不写 Cache Storage。 */
const CACHE = 'voxance-shell-v2';
const SHELL = ['./', './index.html', './assets/app.js', './assets/runtime.js', './assets/index.css', './icon.png', './icon-192.png', './icon-512.png', './manifest.webmanifest', './privacy.html'];
self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || url.pathname.includes('/api/')) return;
  event.respondWith(caches.match(request).then((cached) => {
    const network = fetch(request).then((response) => {
      if (response.ok && response.type === 'basic') {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(request, copy));
      }
      return response;
    }).catch(() => cached || (request.mode === 'navigate' ? caches.match('./index.html') : Promise.reject(new Error('offline'))));
    return cached || network;
  }));
});
