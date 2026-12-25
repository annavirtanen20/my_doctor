// Единственная задача: без интернета показать страницу с номерами 103 и 112 вместо ошибки браузера.
// Здесь медицинские данные, поэтому в кэш попадают ТОЛЬКО два файла из STATIC.
// Страницы, ответы API и листы врача (/doctor/…) не сохраняем никогда, всё берём из сети.
// Поэтому же после обновления сайта люди сразу получают новую версию.
const CACHE = "offline-v1"; // поменялся offline.html — увеличьте номер
const STATIC = ["/offline.html", "/web-doctor-mark.svg"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(STATIC.map((url) => new Request(url, { cache: "reload" }))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(() => caches.match("/offline.html")));
    return;
  }
  // Логотип нужен странице без интернета; остальные запросы worker не трогает
  if (new URL(request.url).pathname === "/web-doctor-mark.svg") {
    event.respondWith(fetch(request).catch(() => caches.match("/web-doctor-mark.svg")));
  }
});
