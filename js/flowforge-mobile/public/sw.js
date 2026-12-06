/* FlowForge mobile service worker: installable app shell + offline fallback. */
const CACHE = "flowforge-mobile-v1";
const SHELL = ["/", "/index.html", "/manifest.webmanifest", "/icon.svg"];

self.addEventListener("install", (event) => {
	event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
	event.waitUntil(
		caches.keys().then((keys) => Promise.all(
			keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))
		)).then(() => self.clients.claim())
	);
});

self.addEventListener("fetch", (event) => {
	const request = event.request;
	if (request.method !== "GET" || new URL(request.url).origin !== self.location.origin) return;
	event.respondWith(
		fetch(request).then((response) => {
			const copy = response.clone();
			caches.open(CACHE).then((cache) => cache.put(request, copy));
			return response;
		}).catch(() => caches.match(request).then((cached) => cached || Response.error()))
	);
});

self.addEventListener("message", (event) => {
	if (event.data && event.data.type === "SYNC_TASKS") {
		self.clients.matchAll().then((clients) => {
			for (const client of clients) client.postMessage({ type: "SYNC_TASKS" });
		});
	}
});
