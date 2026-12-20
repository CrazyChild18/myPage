import type { Item, Provider, Stop } from '@/api/trips'

export type Coord = [number, number]
export type Scope = 'auto' | 'all' | 'segment' | 'departure' | 'arrival'
export interface Point {
  emphasis?: 'focus' | 'muted'
  id: string
  title: string
  lat: number
  lng: number
  number: number
  role?: '出' | '到' | '转'
  mode?: string
  time?: string
}
export interface Route {
  emphasis?: 'focus' | 'muted'
  path: Coord[]
  approx: boolean
  id?: string
  mode?: string
  anchors?: Coord[]
  from?: string
  to?: string
}

export function colorFor(mode?: string) {
  return (
    (
      {
        flight: '#365fc8',
        high_speed_rail: '#714cbd',
        train: '#534792',
        ferry: '#087ea2',
        bus: '#975323',
        subway: '#765393',
        car: '#134e42',
      } as Record<string, string>
    )[mode || ''] || '#176c58'
  )
}
export function paint(line: Route, active: string) {
  const selected = line.emphasis === 'focus' || (!line.emphasis && line.id === active)
  const muted = line.emphasis === 'muted'
  return {
    color: muted ? '#899596' : line.id ? colorFor(line.mode) : selected ? '#007660' : '#287967',
    width: selected ? 5 : muted ? 2.5 : line.id ? 4 : 3.5,
    opacity: selected ? 1 : muted ? 0.55 : 0.85,
    dash: line.approx ? (line.mode === 'flight' ? [10, 6] : line.id ? [6, 5] : [3, 5]) : undefined,
  }
}
export const pointLabel = (p: Point) => p.role || String(p.number)
export const stationLabel = (p: Point) => [p.title, p.time].filter(Boolean).join(' · ')
export const pointColor = (p: Point, active: string) =>
  p.emphasis === 'muted'
    ? '#859292'
    : p.id === active
      ? '#bc532e'
      : p.role
        ? colorFor(p.mode)
        : '#166450'

export type LegKey = { from: string; to: string }

// An item owns its trip to the next stop. At the last stop show the arrival.
// A ticket owns its own journey unless an adjoining connection was clicked.
export function highlight(points: Point[], lines: Route[], active: string, leg?: LegKey) {
  if (!active || !points.some((p) => p.id === active)) return { points, lines }
  const ticket = !leg && lines.some((r) => r.id === active)
  const link = leg
    ? lines.find((r) => r.from === leg.from && r.to === leg.to)
    : lines.find((r) => r.from === active) || lines.find((r) => r.to === active)
  const lit = (p: Point) => {
    if (ticket || !link) return p.id === active
    if (p.id === link.from) return !p.role || p.role === '到'
    if (p.id === link.to) return !p.role || p.role === '出'
    return false
  }
  const chosen = (r: Route) => (ticket ? r.id === active : r === link)
  const style = (on: boolean) => (on ? ('focus' as const) : ('muted' as const))
  return {
    points: points.map((p) => ({ ...p, emphasis: style(lit(p)) })),
    lines: lines
      .map((r) => ({ ...r, emphasis: style(chosen(r)) }))
      .sort((a, b) => Number(a.emphasis === 'focus') - Number(b.emphasis === 'focus')),
  }
}

// Pixel distances keep the tap target independent of geographic zoom.
export function hitRoute(
  lines: Route[],
  project: (c: Coord) => Coord,
  x: number,
  y: number,
  radius = 10,
) {
  let best = radius ** 2
  let hit: Route | undefined
  for (const line of lines) {
    if (line.path.length < 2) continue
    let [a, b] = project(line.path[0])
    for (let i = 1; i < line.path.length; i++) {
      const [u, v] = project(line.path[i])
      const dx = u - a,
        dy = v - b
      const t = Math.min(1, Math.max(0, ((x - a) * dx + (y - b) * dy) / (dx * dx + dy * dy || 1)))
      const d = (x - a - t * dx) ** 2 + (y - b - t * dy) ** 2
      if (d <= best) {
        hit = line
        best = d
      }
      a = u
      b = v
    }
  }
  return hit
}
const valid = (s?: Stop): s is Stop & { lat: number; lng: number } =>
  !!s && s.lat != null && s.lng != null && !!(s.lat || s.lng)
const rad = Math.PI / 180
const wrap = (d: number) => ((((d + 540) % 360) + 360) % 360) - 180
function distance(a: Point, b: Point) {
  const x =
    Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 +
    Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lng - a.lng) * rad) / 2) ** 2
  return 12742 * Math.asin(Math.min(1, Math.sqrt(x)))
}
// Great-circle approximation for drafts and expired flight paths, including the date line.
export function airPath(a: Coord, b: Coord): Coord[] {
  const vector = ([lat, lng]: Coord) => [
    Math.cos(lat * rad) * Math.cos(lng * rad),
    Math.cos(lat * rad) * Math.sin(lng * rad),
    Math.sin(lat * rad),
  ]
  const u = vector(a),
    v = vector(b)
  const angle = Math.acos(
    Math.max(
      -1,
      Math.min(
        1,
        u.reduce((sum, t, i) => sum + t * v[i], 0),
      ),
    ),
  )
  if (Math.sin(angle) < 1e-8) return [a, b]
  return Array.from({ length: 49 }, (_, i) => {
    const t = i / 48
    const [x, y, z] = u.map((c, j) => c * Math.sin((1 - t) * angle) + v[j] * Math.sin(t * angle))
    return [Math.atan2(z, Math.hypot(x, y)) / rad, Math.atan2(y, x) / rad]
  })
}
// Keep the original indexes for edits. A hidden waypoint may still shape an
// existing rail route, but only an explicit change of plane is a visible stop.
export function displayedStops(item: Item) {
  return item.stops
    .map((stop, index) => ({ stop, index }))
    .filter(
      ({ stop, index }) =>
        item.type !== 'transport' ||
        index === 0 ||
        index === item.stops.length - 1 ||
        (item.details.mode === 'flight' && stop.role === 'transfer'),
    )
}
export function segmentLines(item: Item, provider: Provider): Route[] {
  if (item.type !== 'transport' || item.status === 'cancelled') return []
  const mode = item.details.mode || 'other'
  const stops =
    mode === 'flight' ? displayedStops(item) : item.stops.map((stop, index) => ({ stop, index }))
  return stops.slice(1).flatMap(({ stop: b, index: to }, n) => {
    const { stop: a, index: i } = stops[n]
    if (!valid(a) || !valid(b)) return []
    const known = item.routes.find(
      (r) => r.provider === provider && r.from_stop === i && r.to_stop === to && r.geometry?.length > 1,
    )
    const end: Coord[] = [
      [a.lat, a.lng],
      [b.lat, b.lng],
    ]
    const path = known?.geometry || (mode === 'flight' ? airPath(end[0], end[1]) : end)
    return [{ id: item.id, mode, approx: known?.approximate ?? true, path }]
  })
}
export function makePoints(items: Item[]): Point[] {
  return items.flatMap((item, i) =>
    displayedStops(item).flatMap(({ stop: s, index: n }): Point[] => {
      if (!valid(s)) return []
      const last = n === item.stops.length - 1
      const transit = item.type === 'transport'
      return [
        {
          id: item.id,
          number: i + 1,
          lat: s.lat,
          lng: s.lng,
          title: s.name || s.city || item.title,
          ...(transit
            ? {
                role: n === 0 ? '出' : last ? '到' : '转',
                mode: item.details.mode,
                time: n === 0 ? item.time : last ? item.end_time : '',
              }
            : {}),
        },
      ]
    }),
  )
}

export function journeyView(items: Item[], all: Point[], routes: Route[], active: string, scope: Scope) {
  const here = all.find((p) => p.id === active)
  const transfers = items.filter((i) => i.type === 'transport' && i.status !== 'cancelled')
  const direct = transfers.find((i) => i.id === active)
  // Keep nearby points around a selected activity. Choose the closest endpoint of a
  // ticket for the inset, breaking ties in favour of the preceding arrival.
  const nearby =
    here && !direct
      ? all
          .filter((p) => (p.role === '到' || p.role === '出') && transfers.some((t) => t.id === p.id))
          .map((p) => ({ p, km: distance(p, here) }))
          .sort((a, b) => a.km - b.km || Number(b.p.role === '到') - Number(a.p.role === '到'))[0]
      : undefined
  const ticket = direct || transfers.find((i) => i.id === nearby?.p.id)
  const stops = ticket ? all.filter((p) => p.id === ticket.id) : []
  const origin = stops.find((p) => p.role === '出'),
    dest = stops.find((p) => p.role === '到')
  const split =
    origin &&
    dest &&
    (distance(origin, dest) > 70 ||
      ['flight', 'high_speed_rail', 'train', 'ferry'].includes(origin.mode || ''))
  const selected: Scope =
    scope === 'auto' ? (direct && stops.length ? 'segment' : split && here ? 'auto' : 'all') : scope
  const center = selected === 'arrival' ? dest : selected === 'departure' ? origin : here
  let points =
    selected === 'segment'
      ? stops
      : selected === 'all' || !center
        ? all
        : all.filter(
            (p) =>
              distance(center, p) <= 70 &&
              !(
                p.id === ticket?.id &&
                p.role &&
                p.role !==
                  (selected === 'arrival' ? '到' : selected === 'departure' ? '出' : nearby?.p.role)
              ),
          )
  if (!points.length) points = all
  const ids = new Set(points.map((p) => p.id))
  const matches = (id: string | undefined, c: Coord) =>
    points.some(
      (p) => p.id === id && Math.abs(p.lat - c[0]) < 0.00001 && Math.abs(wrap(p.lng - c[1])) < 0.00001,
    )
  const lines = routes.filter((l) => {
    if (selected === 'all') return true
    if (selected === 'segment') return l.id === ticket?.id
    if (!l.path.length || !ids.has(l.id || l.from || '')) return false
    const ends = l.anchors || l.path
    return matches(l.id || l.from, ends[0]) && matches(l.id || l.to, ends[ends.length - 1])
  })
  return { points, lines, ticket, stops, origin, dest, selected, split: !!split }
}

export function fitPath(points: Point[], lines: Route[]) {
  return [...points, ...lines.flatMap((l) => l.path.map(([lat, lng]) => ({ lat, lng })))]
}

// Retain the whole drawing, but don't let a distant flight collapse a selected
// local transfer into a single dot. Normal city trips keep the same framing.
export function cameraPath(points: Point[], lines: Route[]) {
  const all = fitPath(points, lines)
  const selected = lines.filter((l) => l.emphasis === 'focus')
  if (!selected.length) return all
  const local = fitPath(
    points.filter((p) => p.emphasis === 'focus'),
    selected,
  )
  const span = (path: typeof all) => {
    let largest = 0
    for (const p of path) {
      largest = Math.max(largest, Math.abs(p.lat - path[0].lat), Math.abs(wrap(p.lng - path[0].lng)))
    }
    return largest
  }
  return span(all) > Math.max(0.002, span(local)) * 3 ? local : all
}

// Coordinates for an offline route thumbnail and the native fallback. Unwrap
// longitudes around the first point so Pacific crossings remain short.
export function projectRoute(points: Point[], lines: Route[], w: number, h: number) {
  const lng0 = points[0]?.lng || 0
  const raw = (lat: number, lng: number) => ({
    x: wrap(lng - lng0) * rad,
    y: -Math.asinh(Math.tan(Math.max(-85, Math.min(85, lat)) * rad)),
  })
  const coords = fitPath(points, lines).map((p) => raw(p.lat, p.lng))
  if (!coords.length) return { pins: [], pieces: [] }
  const xs = coords.map((p) => p.x),
    ys = coords.map((p) => p.y)
  const x = Math.min(...xs),
    y = Math.min(...ys),
    dx = Math.max(...xs) - x,
    dy = Math.max(...ys) - y
  const ratio = Math.min(w / (dx || 1e-8), h / (dy || 1e-8))
  const xy = (lat: number, lng: number) => {
    const p = raw(lat, lng)
    return { x: w / 2 + (p.x - x - dx / 2) * ratio, y: h / 2 + (p.y - y - dy / 2) * ratio }
  }
  const pins = points.map((p) => ({ ...p, ...xy(p.lat, p.lng) }))
  const pieces = lines.flatMap((l) => {
    const path = l.path.filter(
      (_, i) => i === l.path.length - 1 || i % Math.max(1, Math.ceil(l.path.length / 24)) === 0,
    )
    return path.slice(1).map((coord, i) => {
      const a = xy(...path[i]),
        b = xy(...coord)
      return {
        ...a,
        width: Math.hypot(b.x - a.x, b.y - a.y),
        angle: Math.atan2(b.y - a.y, b.x - a.x) / rad,
        color: paint(l, '').color,
        route: l,
        approx: l.approx,
      }
    })
  })
  return { pins, pieces }
}
