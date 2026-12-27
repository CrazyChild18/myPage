import { test } from 'node:test'
import { transformMap } from '../src/map/gesture.ts'
import assert from 'node:assert/strict'
import {
  makePoints,
  journeyView,
  segmentLines,
  paint,
  projectRoute,
  airPath,
  pointLabel,
  highlight,
  hitRoute,
  fitPath,
  cameraPath,
} from '../src/map/journey.ts'

const a = { name: '朝阳', lat: 39.94, lng: 116.5 },
  b = { name: '承德', lat: 40.91, lng: 117.96 },
  c = { name: '大连北', lat: 39.02, lng: 121.61 }
const train = {
  id: 'rail',
  type: 'transport',
  details: { mode: 'high_speed_rail' },
  stops: [a, b, c],
  time: '08:20',
  end_time: '13:04',
  routes: [],
}
const hotel = { id: 'hotel', type: 'lodging', stops: [{ name: '广场', lat: 38.88, lng: 121.59 }] }
const list = [train, hotel]
const points = makePoints(list)
const leg = {
  from: 'rail',
  to: 'hotel',
  approx: false,
  path: [
    [39.02, 121.61],
    [38.88, 121.59],
  ],
}
const routes = [leg, ...segmentLines(train, 'amap')]
const scene = (active, scope = 'auto') => journeyView(list, points, routes, active, scope)

test('day overview retains every stop and includes transfer bends in the visible bounds', () => {
  const curved = { ...leg, path: [leg.path[0], [41, 119], leg.path[1]] }
  const overview = highlight(points, [curved, ...routes], '')
  assert.equal(overview.points, points)
  assert.ok(overview.lines.every((l) => !l.emphasis))
  assert.ok(fitPath(points, [curved]).some((p) => p.lat === 41 && p.lng === 119))
})
test('a stop lights both connections, an explicit leg lights only its two ends', () => {
  const ps = ['one', 'two', 'three', 'four'].map((id, lng) => ({ id, lat: 30, lng }))
  const edges = [
    {
      from: 'one',
      to: 'two',
      path: [
        [30, 0],
        [31, 0.5],
        [30, 1],
      ],
    },
    {
      from: 'two',
      to: 'three',
      path: [
        [30, 1],
        [30, 2],
      ],
    },
    {
      from: 'three',
      to: 'four',
      path: [
        [30, 2],
        [30, 3],
      ],
    },
  ]
  const lit = (view) => view.points.filter((p) => p.emphasis === 'focus').map((p) => p.id)
  const middle = highlight(ps, edges, 'two')
  assert.deepEqual(lit(middle), ['one', 'two', 'three'])
  assert.deepEqual(
    middle.lines.map((l) => l.emphasis),
    ['muted', 'focus', 'focus'],
  )
  assert.equal(paint(middle.lines[0], 'two').color, '#899596')
  assert.ok(paint(middle.lines[1], 'two').width > paint(middle.lines[0], 'two').width)
  assert.ok(cameraPath(middle.points, middle.lines).some((p) => p.lat === 31))
  assert.ok(cameraPath(middle.points, middle.lines).every((p) => p.lng <= 2))
  assert.deepEqual(lit(highlight(ps, edges, 'one')), ['one', 'two'])
  assert.deepEqual(lit(highlight(ps, edges, 'four')), ['three', 'four'])
  const single = highlight(ps, edges, 'two', edges[1])
  assert.deepEqual(lit(single), ['two', 'three'])
  assert.equal(single.lines.filter((l) => l.emphasis === 'focus').length, 1)
  assert.equal(highlight(ps, edges, 'unknown').lines, edges)
  const alone = highlight(ps, [], 'two')
  assert.deepEqual(lit(alone), ['two'])
  assert.equal(cameraPath(alone.points, alone.lines).length, 1)
})
test('ticket and its connection can be selected separately without hiding other lines', () => {
  const whole = highlight(points, routes, 'rail')
  assert.deepEqual(
    whole.lines.map((l) => l.emphasis),
    ['muted', 'focus', 'focus'],
  )
  const arrival = highlight(points, routes, 'rail', leg)
  assert.deepEqual(
    arrival.points.map((p) => p.emphasis),
    ['muted', 'focus', 'focus'],
  )
  assert.equal(arrival.lines.at(-1).from, 'rail')
  assert.equal(arrival.lines.length, routes.length)
  assert.ok(cameraPath(arrival.points, arrival.lines).every((p) => p.lng > 121))
  assert.ok(cameraPath(points, routes).some((p) => p.lng < 117))
})
test('route tap uses nearest visible edge, handles duplicate vertices, empty space clears', () => {
  const a = {
      path: [
        [0, 0],
        [0, 0],
        [60, 0],
      ],
    },
    b = {
      path: [
        [0, 10],
        [60, 10],
      ],
    }
  assert.equal(
    hitRoute([a, b], (c) => c, 38, 2),
    a,
  )
  assert.equal(
    hitRoute([a, b], (c) => c, 38, 8),
    b,
  )
  assert.equal(
    hitRoute([a, b], (c) => c, 80, 0),
    undefined,
  )
  assert.equal(
    hitRoute([a, b], (c) => c, 0, 0),
    a,
  )
})

test('ticket endpoints retain roles, schedule, and day numbering across views', () => {
  assert.deepEqual(points.map(pointLabel), ['出', '到', '2'])
  assert.equal(points[1].time, '13:04')
  assert.deepEqual(
    scene('rail').lines.map((l) => l.id),
    ['rail', 'rail'],
  )
  assert.deepEqual(scene('hotel').points.map(pointLabel), ['到', '2'])
  assert.deepEqual(scene('rail', 'arrival').lines, [leg])
  assert.deepEqual(scene('rail', 'departure').points.map(pointLabel), ['出'])
  assert.equal(scene('rail', 'all').lines.length, 3)
  assert.equal(scene('hotel', 'segment').ticket.id, 'rail')
})
test('hidden rail bends stay inside the map without adding station markers', () => {
  const rail = scene('rail')
  const preview = projectRoute(rail.points, rail.lines, 54, 23)
  assert.equal(preview.pins.length, 2)
  assert.ok(preview.pieces.every(({ x, y }) => x >= 0 && x <= 54 && y >= 0 && y <= 23))
})

test('missing stops do not bridge gaps, provider-specific shapes are matched per segment', () => {
  const shape = {
    from_stop: 0,
    to_stop: 1,
    provider: 'google',
    geometry: [
      [39.94, 116.5],
      [40, 117],
      [40.91, 117.96],
    ],
    approximate: false,
  }
  const partial = { ...train, routes: [shape] }
  assert.deepEqual(
    segmentLines(partial, 'google').map((l) => l.approx),
    [false, true],
  )
  assert.equal(segmentLines(partial, 'amap')[0].path.length, 2)
  assert.equal(segmentLines({ ...partial, stops: [a, {}, c] }, 'amap').length, 0)
  assert.deepEqual(makePoints([{ ...train, stops: [{}, b, c] }]).map(pointLabel), ['到'])
  assert.deepEqual(segmentLines({ ...train, status: 'cancelled' }, 'amap'), [])
})
test('visual treatment distinguishes ticket types from local transfers', () => {
  const flight = segmentLines({ ...train, details: { mode: 'flight' }, stops: [a, c] }, 'amap')[0]
  assert.ok(flight.path.length > 10)
  assert.notEqual(paint(flight, 'rail').color, paint(routes[1], 'rail').color)
  assert.ok(paint(flight, 'rail').width > paint(leg, 'rail').width)
  assert.ok(paint(flight, 'rail').dash)
  assert.equal(paint(leg, 'rail').dash, undefined)
})
test('Pacific crossing and a single point produce finite thumbnail positions', () => {
  const path = airPath([48, 176], [52, -175])
  assert.ok(path.every(([, lng]) => Math.abs(lng) > 170))
  const p = projectRoute(
    [
      { lat: 48, lng: 176 },
      { lat: 52, lng: -175 },
    ],
    [{ id: 'plane', path }],
    54,
    23,
  )
  assert.ok(p.pieces.length && p.pieces.every((l) => l.width < 8))
  assert.equal(projectRoute([points[0]], [], 54, 23).pins[0].x, 27)
})
test('local days and a ticket without coordinates retain the rest of the day', () => {
  const local = [{ ...train, stops: [{}, {}] }, hotel]
  assert.deepEqual(journeyView(local, makePoints(local), [], 'rail', 'auto').points.map(pointLabel), [
    '2',
  ])
  assert.equal(journeyView([hotel], makePoints([hotel]), [], 'hotel', 'auto').selected, 'all')
})

test('only explicit flight transfers add a marker and break a direct flight into legs', () => {
  const direct = { ...train, details: { mode: 'flight' } }
  assert.deepEqual(makePoints([direct]).map(pointLabel), ['出', '到'])
  assert.equal(segmentLines(direct, 'amap').length, 1)
  const change = { ...direct, stops: [a, { ...b, role: 'transfer' }, c] }
  assert.deepEqual(makePoints([change]).map(pointLabel), ['出', '转', '到'])
  assert.equal(segmentLines(change, 'amap').length, 2)
  assert.equal(
    segmentLines({ ...change, stops: [a, { role: 'transfer', name: '机场' }, c] }, 'amap').length,
    0,
  )
})

test('pinch keeps the midpoint anchored and panning continues after a finger lifts', () => {
  const camera = { x: 60, y: 100, scale: 200 }
  const a = { x: 100, y: 150 },
    b = { x: 200, y: 150 },
    c = { x: 300, y: 150 }
  const enlarged = transformMap(camera, b, c, a)
  assert.deepEqual(enlarged, { x: 20, y: 50, scale: 400 })
  assert.deepEqual(transformMap(enlarged, c, b, a), camera)
  assert.deepEqual(transformMap(enlarged, c, b), { x: -80, y: 50, scale: 400 })
})

test('pinching through coincident fingers keeps scale finite and bounded', () => {
  const a = { x: 0, y: 0 },
    b = { x: 150, y: 0 }
  const near = transformMap({ x: 0, y: 0, scale: 100 }, b, a, a)
  assert.equal(near.scale, 35)
  assert.equal(transformMap({ ...near, scale: 1e6 }, a, b, a).scale, 3e6)
})
