import type { Item, Stop, TravelMode } from '@/api/trips'

export const modeNames = { car: '驾车', walk: '步行', transit: '公交' }
export const modeIcons = { car: 'car', walk: 'footprints', transit: 'bus' }
export const modes: TravelMode[] = ['car', 'walk', 'transit']
export const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v))
export const clock = (m: number) =>
  String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0')
export function minute(t: string) {
  const [h, m] = t.split(':').map(Number)
  return h * 60 + m || 0
}

const formatters = new Map<string, Intl.DateTimeFormat>()
export function localClock(date: Date, zone: string) {
  try {
    const fmt =
      formatters.get(zone) ??
      new Intl.DateTimeFormat('en-GB', {
        timeZone: zone,
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hourCycle: 'h23',
      })
    formatters.set(zone, fmt)
    const parts = Object.fromEntries(fmt.formatToParts(date).map((p) => [p.type, p.value]))
    return {
      day: [parts.year, parts.month, parts.day].join('-'),
      minute: (Number(parts.hour) % 24) * 60 + Number(parts.minute),
    }
  } catch {
    // Some native webviews lack Intl. Never label device time as a different zone.
    if (zone !== 'Asia/Shanghai') return
    const china = new Date(date.getTime() + 8 * 3600000)
    return {
      day: china.toISOString().slice(0, 10),
      minute: china.getUTCHours() * 60 + china.getUTCMinutes(),
    }
  }
}
function instant(day: string, time: string, zone: string) {
  const wall = Date.parse(day + 'T' + time + ':00Z')
  let utc = wall
  for (let i = 0; i < 2; i++) {
    const parts = localClock(new Date(utc), zone)
    if (!parts) return NaN
    const delta = wall - (Date.parse(parts.day + 'T00:00:00Z') + parts.minute * 60000)
    if (!delta) break
    utc += delta
  }
  return utc / 60000
}
export function interval(item: Item, day: string) {
  const overnight = item.type === 'lodging' && item.end_date > item.date
  const checkout = overnight && item.date < day && item.end_date === day
  const start = checkout ? minute(item.end_time) : item.date < day ? 0 : minute(item.time)
  const end = overnight ? start : item.end_date > day ? 1440 : Math.max(start, minute(item.end_time))
  return { start, end, overnight, checkout }
}
export function dayItems(items: Item[], day: string) {
  if (!day || day === 'later') return items
  return items.slice().sort((a, b) => interval(a, day).start - interval(b, day).start)
}

export function blocksFor(items: Item[], day: string, scale: number) {
  const rows = items.map((item, i) => {
    const span = interval(item, day)
    const top = span.start * scale
    const height = Math.max(39, (span.end - span.start) * scale - 2)
    return { ...span, item, number: i + 1, top, height, lane: 0, count: 1, conflict: false }
  })
  // Minimum-size cards may collide visually even when the actual times don't.
  let ends: number[] = [],
    first = 0
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i]
    if (ends.every((end) => end <= r.top)) {
      ends = []
      first = i
    }
    const lane = ends.findIndex((end) => end <= r.top)
    r.lane = lane < 0 ? ends.length : lane
    ends[r.lane] = r.top + r.height + 1
    for (let j = first; j <= i; j++) rows[j].count = ends.length
  }
  // Collision lanes use wall time and minimum card height. Only overlapping instants
  // count as conflicts, including when departure and arrival have different zones.
  const mixed = items.some((i) => i.timezone !== items[0].timezone || i.end_timezone !== i.timezone)
  const spans = rows
    .filter((r) => r.item.type !== 'lodging' && r.item.status !== 'cancelled')
    .map((row) => {
      const i = row.item
      const start = mixed ? instant(i.date, i.time, i.timezone) : row.start
      const end = mixed ? instant(i.end_date, i.end_time, i.end_timezone) : row.end
      return { row, start, end }
    })
    .filter((r) => r.end > r.start)
    .sort((a, b) => a.start - b.start)
  const groups = new Map<string, (typeof spans)[number]>()
  for (const span of spans) {
    const key = span.row.item.parent_item_id || ''
    const latest = groups.get(key)
    if (latest && latest.end > span.start) latest.row.conflict = span.row.conflict = true
    if (!latest || span.end > latest.end) groups.set(key, span)
  }
  return rows
}

export function dragged(item: Item, action: 'move' | 'resize', delta: number) {
  const start = minute(item.time),
    end = minute(item.end_time)
  const shift = Math.round(delta / 15) * 15
  if (action === 'resize')
    return { time: item.time, end_time: clock(clamp(end + shift, start + 1, 1439)) }
  const offset = clamp(shift, -start, 1439 - Math.max(start, end))
  return { time: clock(start + offset), end_time: clock(end + offset) }
}
export type Coord = [number, number]
export interface LegResult {
  available: boolean
  duration_s?: number
  geometry?: Coord[]
  distance_m?: number
}
export function coord(p?: Stop): Coord | undefined {
  if (p?.lat == null || p.lng == null || (!p.lat && !p.lng)) return
  return [p.lat, p.lng]
}
function estimate(a: Coord, b: Coord, mode: TravelMode) {
  const rad = Math.PI / 180
  const v =
    Math.sin(((a[0] - b[0]) * rad) / 2) ** 2 +
    Math.cos(a[0] * rad) * Math.cos(b[0] * rad) * Math.sin(((a[1] - b[1]) * rad) / 2) ** 2
  const km = 12742 * Math.asin(Math.sqrt(Math.min(1, v)))
  if (km < 0.02) return 0
  return (
    Math.ceil((km * 1.25 * 60) / { car: 30, walk: 4.5, transit: 22 }[mode]) +
    (mode === 'transit' ? 8 : 0)
  )
}
export function dayLegs(items: Item[], day: string) {
  if (!day || day === 'later') return []
  const stops = items.filter(
    (i) => i.status !== 'cancelled' && !(i.type === 'lodging' && i.date < day && i.end_date > day),
  )
  const previous = new Map<string, Item>()
  return stops.flatMap((to) => {
    const key = to.parent_item_id || ''
    const from = previous.get(key)
    previous.set(key, to)
    if (!from) return []
    const mode = from.onward_mode || 'car'
    const a = coord(from.stops[from.stops.length - 1]),
      b = coord(to.stops[0])
    const prev = interval(from, day),
      next = interval(to, day)
    const checkin = prev.overnight && !prev.checkout
    const start = instant(
      checkin ? from.date : from.end_date,
      checkin ? from.time : from.end_time,
      checkin ? from.timezone : from.end_timezone,
    )
    const finish = instant(
      next.checkout ? to.end_date : to.date,
      next.checkout ? to.end_time : to.time,
      next.checkout ? to.end_timezone : to.timezone,
    )
    // Only measure usable gaps. Concurrent stops have no transfer window.
    const absolute = Number.isFinite(start + finish)
    const departure = absolute ? start : prev.end
    const arrival = absolute ? finish : next.start
    const gap = arrival < departure ? null : arrival - departure
    const coords = a && b ? [a, b] : []
    return [{ from: from.id, to: to.id, mode, coords, gap, guess: a && b ? estimate(a, b, mode) : null }]
  })
}
export function describeLeg(leg: ReturnType<typeof dayLegs>[number], result?: LegResult) {
  const real = !!result?.available && !!result.duration_s
  const duration = real ? Math.ceil(result!.duration_s! / 60) : leg.guess
  const spare = duration === null || leg.gap === null ? null : leg.gap - duration
  const status = leg.gap === null ? 'conflict' : spare !== null && spare < 10 ? 'tight' : ''
  const note =
    leg.gap === null
      ? '时段重叠'
      : spare === null
        ? '缺少坐标'
        : spare < 0
          ? '差 ' + -spare + ' 分'
          : '余 ' + spare + ' 分'
  const label =
    modeNames[leg.mode] + (duration === null ? '' : (real ? ' ' : ' 估算 ') + duration + ' 分')
  return {
    ...leg,
    real,
    duration,
    spare,
    status,
    note,
    label,
    path: real && result?.geometry ? result.geometry : leg.coords,
  }
}
export type Leg = ReturnType<typeof describeLeg>

// Use the full interval, not a single day's clipped rendering. Suggestions are never saved automatically.
export function parentOptions(item: Item, items: Item[]) {
  if (item.type === 'lodging' || !item.time || !item.end_time) return []
  const start = instant(item.date, item.time, item.timezone),
    end = instant(item.end_date, item.end_time, item.end_timezone)
  // Native engines without Intl can still compare local times within one common zone.
  if (end < start) return []
  return items.filter((p) => {
    if (
      p.id === item.id ||
      p.type !== 'activity' ||
      p.details?.activity_subtype === 'meal' ||
      !p.time ||
      !p.end_time ||
      p.status === 'cancelled'
    )
      return false
    if (
      !Number.isFinite(start + end) &&
      item.timezone === item.end_timezone &&
      item.timezone === p.timezone &&
      item.timezone === p.end_timezone
    ) {
      const a = p.date + p.time,
        b = p.end_date + p.end_time,
        c = item.date + item.time,
        d = item.end_date + item.end_time
      return a <= c && c <= d && c < b && d <= b && (a !== c || b !== d)
    }
    const from = instant(p.date, p.time, p.timezone),
      to = instant(p.end_date, p.end_time, p.end_timezone)
    return from <= start && end <= to && start < to && to - from > end - start
  })
}

// Suggest a slot in the same local day. Keep the final choice in the editable draft.
export function insideSlot(group: Item, items: Item[]) {
  const begin = minute(group.time),
    end = minute(group.end_time)
  const desired = Math.min(60, Math.floor((end - begin) / 2))
  const center = (begin + end) / 2
  const spans = items
    .filter(
      (i) =>
        i.parent_item_id === group.id &&
        i.status !== 'cancelled' &&
        i.timezone === group.timezone &&
        i.end_timezone === group.timezone,
    )
    .map((i) => [minute(i.time), minute(i.end_time)])
    .sort((a, b) => a[0] - b[0])
  let cursor = begin
  const slots = []
  for (const [start, finish] of [...spans, [end, end]]) {
    if (start > cursor) {
      const duration = Math.min(desired, start - cursor)
      const at = clamp(
        begin + Math.round((center - duration / 2 - begin) / 15) * 15,
        cursor,
        start - duration,
      )
      slots.push({ at, duration })
    }
    cursor = Math.max(cursor, finish)
  }
  return slots.sort(
    (a, b) =>
      b.duration - a.duration ||
      Math.abs(a.at + a.duration / 2 - center) - Math.abs(b.at + b.duration / 2 - center),
  )[0]
}

export function railLayout(items: Item[], day: string, hourWidth: number) {
  // Longer events starting at the same time sit above their shorter companions.
  // Keep the original indexes for map markers and the tour.
  const rows = items
    .map((item, i) => ({ item, number: i + 1, ...interval(item, day) }))
    .sort((a, b) => a.start - b.start || b.end - a.end)
  const ends: number[] = []
  const lanes = new Map<string, number>()
  return rows.map((row) => {
    const left = (row.start * hourWidth) / 60
    const width = Math.max(44, ((row.end - row.start) * hourWidth) / 60 - 3)
    // Another overlapping visit may have ended since the parent started.
    // Keep this child below its own parent even when an earlier lane is now free.
    const parentLane = lanes.get(row.item.parent_item_id || '') ?? -1
    let lane = ends.findIndex((x, n) => n > parentLane && x <= left)
    if (lane < 0) lane = ends.length
    lanes.set(row.item.id, lane)
    ends[lane] = left + width + 3
    return { ...row, left, width, lane }
  })
}

export function railLinks(rows: ReturnType<typeof railLayout>, legs: Leg[], hourWidth: number) {
  const byId = new Map(rows.map((r) => [r.item.id, r]))
  return legs.flatMap((leg) => {
    const a = byId.get(leg.from),
      b = byId.get(leg.to)
    if (
      !a ||
      !b ||
      a.lane !== b.lane ||
      !leg.gap ||
      leg.gap !== b.start - a.end ||
      leg.duration === null
    )
      return []
    const left = a.left + a.width + 2,
      width = b.left - left - 2
    if (
      width < 27 ||
      rows.some(
        (r) => r !== a && r !== b && r.lane === a.lane && r.left + r.width > left && r.left < b.left,
      )
    )
      return []
    const at = a.end + leg.duration
    const drive = Math.min(width, Math.max(28, (leg.duration * hourWidth) / 60))
    const showGap =
      width - drive >= 68 &&
      leg.spare !== null &&
      leg.spare > 0 &&
      !rows.some((r) => r.item.status !== 'cancelled' && r.start < b.start && r.end > at)
    return [
      {
        leg,
        left,
        lane: a.lane,
        drive: showGap ? drive : width,
        free: showGap ? width - drive : 0,
        at,
      },
    ]
  })
}
