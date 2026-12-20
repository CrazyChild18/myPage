import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  makePoints,
  journeyView,
  segmentLines,
  paint,
  projectRoute,
  airPath,
  pointLabel,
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
test('tour interpolation wraps at the date line', async () => {
  const { tourPath } = await import('../src/map/journey.ts')
  const at = tourPath([
    {
      path: [
        [42, 178],
        [42, -178],
      ],
    },
  ])
  assert.equal(Math.abs(at(0.5).lng), 180)
  assert.equal(at(1).lng, -178)
  assert.equal(tourPath([]), undefined)
})
