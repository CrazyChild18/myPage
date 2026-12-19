import type { Item } from '@/api/trips'

// Derived geometry, revisions and timestamps may change without an edit to a stop.
function comparable(item: Item) {
  const { routes, revision, day_index, span_end_day_index, ...fields } = item as Item &
    Record<string, unknown>
  return JSON.stringify(fields)
}

export function rebaseDraft(base: Item[], local: Item[], remote: Item[]) {
  const original = new Map(base.map((i) => [i.id, i]))
  const current = new Map(local.map((i) => [i.id, i]))
  const fresh = new Map(remote.map((i) => [i.id, i]))
  const collisions: string[] = []
  for (const prev of base) {
    const mine = current.get(prev.id),
      other = fresh.get(prev.id)
    const before = comparable(prev),
      a = mine && comparable(mine),
      b = other && comparable(other)
    if (a === before || a === b) continue
    if (b !== before) {
      collisions.push(prev.title)
      continue
    }
    if (mine) fresh.set(prev.id, mine)
    else fresh.delete(prev.id)
  }
  for (const item of local) if (!original.has(item.id)) fresh.set(item.id, item)
  return { collisions, items: [...fresh.values()].sort(compareItems) }
}

export function compareItems(a: Item, b: Item) {
  return (
    (a.date || '9999').localeCompare(b.date || '9999') ||
    (a.sort_order ?? minutes(a.time)) - (b.sort_order ?? minutes(b.time)) ||
    a.time.localeCompare(b.time)
  )
}

export function minutes(time: string) {
  const [hour, minute] = time.split(':').map(Number)
  return hour * 60 + minute || 0
}
