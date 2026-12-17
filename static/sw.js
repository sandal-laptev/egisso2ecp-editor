/* Минимальный service worker: приложение устанавливается как PWA,
   но данные не кэшируются — все запросы идут в сеть. */
self.addEventListener("install", function () {
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", function (event) {
  // намеренно не кэшируем ответы: приложение работает с актуальными данными
  if (event.request.method !== "GET") return;
});
