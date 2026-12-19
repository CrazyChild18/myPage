export async function cache(key: string, data?: unknown, removePrefix = false): Promise<any> {
  // #ifdef H5
  if (typeof indexedDB !== 'undefined') {
    const db = await new Promise<IDBDatabase>((ok, no) => {
      const req = indexedDB.open('voyage-v6', 1)
      req.onupgradeneeded = () => req.result.createObjectStore('trips')
      req.onsuccess = () => ok(req.result)
      req.onerror = () => no(req.error)
    })
    try {
      return await new Promise((ok, no) => {
        const tx = db.transaction('trips', data === undefined ? 'readonly' : 'readwrite'),
          store = tx.objectStore('trips')
        const req = removePrefix
          ? store.delete(IDBKeyRange.bound(key, key + '\uffff'))
          : data === undefined
            ? store.get(key)
            : data === null
              ? store.delete(key)
              : store.put(JSON.parse(JSON.stringify(data)), key)
        tx.oncomplete = () => ok(req.result)
        tx.onabort = () => no(tx.error)
      })
    } finally {
      db.close()
    }
  }
  // #endif
  if (removePrefix) {
    for (const name of uni.getStorageInfoSync().keys)
      if (name.startsWith(key)) uni.removeStorageSync(name)
    return
  }
  if (data === undefined) return uni.getStorageSync(key)
  if (data === null) uni.removeStorageSync(key)
  else uni.setStorageSync(key, data)
}
// A sign-out removes private snapshots, retaining unsent drafts for that account.
export async function clearSnapshots(userId: string) {
  await cache('bundle-' + userId + '-', null, true)
}
