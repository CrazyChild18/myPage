// Replaces the legacy React worker at its registered URL during the cutover.
// Leave other applications, open tabs and local drafts untouched.
self.addEventListener('install', (event) => event.waitUntil(self.skipWaiting()))
self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys()
    await Promise.all(keys.filter((key) => /^voyage-(app|map|api)-/.test(key))
      .map((key) => caches.delete(key)))
    await self.registration.unregister()
  })())
})
