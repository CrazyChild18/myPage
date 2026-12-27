import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  blocksFor,
  railLayout,
  railLinks,
  parentOptions,
  insideSlot,
  dayItems,
  itemsForDay,
  agendaTime,
  dayLegs,
  describeLeg,
  dragged,
  interval,
  localClock,
} from '../src/stores/calendar.ts'
import { camera } from '../src/map/viewport.ts'

const day = '2027-02-03'
const place = { lat: 38.91, lng: 121.6 }
const a = {
  id: 'A',
  type: 'activity',
  date: day,
  end_date: day,
  time: '09:00',
  end_time: '10:30',
  timezone: 'Asia/Shanghai',
  end_timezone: 'Asia/Shanghai',
  stops: [place],
}
const b = { ...a, id: 'B', time: '11:00', end_time: '12:00', stops: [{ lat: 38.92, lng: 121.7 }] }
test('agenda and planner share the same days including stays, empty days and undated ideas', () => {
  const hotel = { ...a, type: 'lodging', id: 'H', time: '21:00', end_date: '2027-02-05' }
  const later = { ...b, status: 'unscheduled', id: 'U' }
  const list = [hotel, b, later, a]
  assert.deepEqual(itemsForDay(list, day), [a, b, hotel])
  assert.deepEqual(itemsForDay(list, '2027-02-04'), [hotel])
  assert.deepEqual(itemsForDay(list, '2027-02-06'), [])
  assert.deepEqual(itemsForDay(list, 'later'), [later])
  assert.equal(itemsForDay(list, ''), list)
  assert.deepEqual(agendaTime(hotel, day), { start: '21:00', end: '入住' })
  assert.deepEqual(agendaTime(hotel, '2027-02-04'), { start: '续住', end: '' })
  assert.deepEqual(agendaTime(hotel, '2027-02-05'), { start: '10:30', end: '退房' })
  assert.equal(agendaTime(later, 'later').start, '待排')
})
test('overnight ticket uses each endpoint local time, no midnight placeholder', () => {
  const leg = { ...b, type: 'transport', time: '23:10', end_date: '2027-02-04', end_time: '06:20' }
  assert.deepEqual(agendaTime(leg, day), { start: '23:10', end: '跨天' })
  assert.deepEqual(agendaTime(leg, leg.end_date), { start: '06:20', end: '抵达' })
  assert.deepEqual(agendaTime(b, day), { start: '11:00', end: '12:00' })
})
test('daily time order is independent of list order and scales in minutes', () => {
  const list = [b, a]
  const ordered = dayItems(list, day)
  assert.deepEqual(ordered, [a, b])
  assert.equal(dayItems(list, ''), list)
  assert.equal(dayItems(list, 'later'), list)
  const [first, second] = blocksFor(ordered, day, 1.5)
  assert.equal(first.top, 810)
  assert.equal(second.top - first.top, 180)
  assert.equal(first.height, 133)
})
test('concurrent items keep their own lanes and numbers without warning states', () => {
  const items = [{ ...a, end_time: '11:15', overlaps_with: b.id }, b]
  const cards = blocksFor(items, day, 1)
  assert.deepEqual(
    cards.map((r) => [r.number, r.lane, r.count]),
    [
      [1, 0, 2],
      [2, 1, 2],
    ],
  )
  assert.ok(cards.every((r) => !('conflict' in r)))
  const rows = railLayout(items, day, 100)
  assert.deepEqual(
    rows.map((r) => [r.number, r.lane]),
    [
      [1, 0],
      [2, 1],
    ],
  )
  const [leg] = dayLegs(items, day)
  assert.deepEqual(railLinks(rows, [describeLeg(leg)], 100), [])
})
test('short events in adjacent time slots share columns only when cards touch', () => {
  const instant = { ...a, time: '10:55', end_time: '10:55' }
  const cards = blocksFor([instant, b], day, 1)
  assert.equal(cards[0].count, 2)
  assert.equal(cards[1].lane, 1)
  assert.equal(blocksFor([a, b], day, 1)[1].count, 1)
})
test('move and resize snap, preserve duration on move and stay on the same date', () => {
  assert.deepEqual(dragged(a, 'move', 22), { time: '09:15', end_time: '10:45' })
  assert.deepEqual(dragged(a, 'move', -600), { time: '00:00', end_time: '01:30' })
  assert.deepEqual(dragged(a, 'move', 1200), { time: '22:29', end_time: '23:59' })
  assert.deepEqual(dragged(a, 'resize', 32), { time: '09:00', end_time: '11:00' })
  assert.equal(dragged(a, 'resize', -200).end_time, '09:01')
})
test('overnight clips to midnight and lodging only anchors arrival or checkout', () => {
  const next = '2027-02-04',
    flight = { ...a, end_date: next, end_time: '01:30' }
  assert.equal(interval(flight, day).end, 1440)
  assert.equal(interval(flight, next).start, 0)
  assert.equal(interval(flight, next).end, 90)
  const stay = { ...flight, type: 'lodging' }
  assert.equal(interval(stay, day).end, 540)
  assert.equal(interval(stay, next).start, 90)
  assert.equal(interval(stay, next).checkout, true)
})
test('transfer uses last to first, skips cancelled stops and separates estimates from routes', () => {
  const [leg] = dayLegs(
    [{ ...a, stops: [{}, place], onward_mode: 'walk' }, { ...a, status: 'cancelled' }, b],
    day,
  )
  assert.equal(leg.mode, 'walk')
  assert.equal(leg.gap, 30)
  assert.deepEqual(leg.coords, [
    [38.91, 121.6],
    [38.92, 121.7],
  ])
  const guess = describeLeg(leg)
  assert.equal(guess.real, false)
  assert.match(guess.label, /估算/)
  assert.equal(guess.status, 'tight')
  const real = describeLeg(leg, { available: true, duration_s: 1201, geometry: leg.coords })
  assert.equal(real.spare, 9)
  assert.equal(real.real, true)
  const tight = describeLeg({ ...leg, gap: 0 }, { available: true, duration_s: 240 })
  assert.equal(tight.note, '差 4 分')
  assert.equal(describeLeg(dayLegs([{ ...a, stops: [] }, b], day)[0]).duration, null)
})
test('trip-zone clock and cross-zone transfer use absolute time', () => {
  assert.deepEqual(localClock(new Date('2027-02-02T16:15:00Z'), 'Asia/Shanghai'), { day, minute: 15 })
  const [leg] = dayLegs([a, { ...b, timezone: 'Asia/Tokyo' }], day)
  assert.equal(leg.gap, null)
  assert.equal(describeLeg(leg).status, '')
})
test('overlapping stops have no transfer window or overlap minute count', () => {
  const [leg] = dayLegs([{ ...a, end_time: '13:10' }, b], day)
  const shown = describeLeg(leg, { available: true, duration_s: 240 })
  assert.equal(shown.gap, null)
  assert.equal(shown.spare, null)
  assert.equal(shown.duration, 4)
  assert.equal(shown.note, '')
  assert.equal(shown.status, '')
  assert.equal(shown.description, shown.label)
})

test('camera keeps the trip between the panels and wraps across the dateline', () => {
  const points = [
    { lat: 0, lng: 179 },
    { lat: 0, lng: -179 },
  ]
  const center = camera(points, 1400, 800, { width: 600, center: 700 })
  assert.equal(Math.abs(center.lng), 180)
  assert.ok(center.zoom >= 8)
  const right = camera([place], 1400, 800, { width: 1000, center: 900 })
  assert.ok(Math.abs(((place.lng - right.lng) / 360) * 256 * 2 ** right.zoom - 200) < 0.01)
})

test('nested stops stack below the long visit while retaining map indexes and sibling routing', () => {
  const park = { ...a, id: 'park', end_time: '14:00' }
  const meal = { ...a, id: 'meal', parent_item_id: park.id }
  const ride = { ...b, parent_item_id: park.id }
  const hotel = { ...a, id: 'hotel', time: '14:30', end_time: '15:00' }
  const list = [meal, park, ride, hotel]
  const rows = railLayout(list, day, 100)
  assert.deepEqual(
    rows.map((x) => [x.number, x.lane]),
    [
      [2, 0],
      [1, 1],
      [3, 1],
      [4, 0],
    ],
  )
  assert.deepEqual(
    dayLegs(list, day).map((x) => [x.from, x.to, x.gap]),
    [
      ['meal', 'B', 30],
      ['park', 'hotel', 30],
    ],
  )
  assert.deepEqual(
    blocksFor(list, day, 1).map((r) => r.count),
    [2, 2, 2, 1],
  )
  assert.deepEqual(parentOptions(meal, list), [park])
  assert.deepEqual(parentOptions(park, list), [])
  assert.deepEqual(parentOptions({ ...meal, end_time: '14:10' }, list), [])
})
test('short events stay tappable and a third overlapping event has a separate lane', () => {
  const items = [
    a,
    { ...a, id: 'M', time: '09:01', end_time: '09:05' },
    { ...a, id: 'N', time: '09:06', end_time: '09:08' },
  ]
  const rows = railLayout(items, day, 100)
  assert.deepEqual(
    rows.map((x) => x.lane),
    [0, 1, 2],
  )
  assert.ok(rows.every((x) => x.width >= 44))
  assert.equal(
    railLinks(
      rows,
      dayLegs(items, day).map((l) => describeLeg(l)),
      100,
    ).length,
    0,
  )
})
test('horizontal free time subtracts the leg and excludes occupied periods', () => {
  const list = [a, { ...b, time: '12:00', end_time: '13:00' }]
  const legs = dayLegs(list, day).map((l) => describeLeg(l, { available: true, duration_s: 600 }))
  const [link] = railLinks(railLayout(list, day, 100), legs, 100)
  assert.equal(link.at, 640)
  assert.ok(link.free > 0)
  const occupied = railLayout([...list, { ...a, id: 'p', time: '10:45', end_time: '11:05' }], day, 100)
  assert.equal(railLinks(occupied, legs, 100).length, 0)
})

test('inside slot finds unused time and respects a fully occupied visit', () => {
  const group = { ...a, end_time: '13:00' }
  const lunch = { ...b, parent_item_id: 'A', time: '10:00', end_time: '12:00' }
  const first = insideSlot(group, [lunch])
  assert.ok(first.at + first.duration <= 600 || first.at >= 720)
  assert.equal(first.duration, 60)
  assert.equal(
    insideSlot(group, [
      lunch,
      { ...lunch, time: '09:00', end_time: '11:00' },
      { ...lunch, time: '12:00', end_time: '13:00' },
    ]),
    undefined,
  )
})

test('nested blocks remain below the visit when a prior lane becomes free', () => {
  const outside = { ...a, time: '09:00', end_time: '10:30' }
  const visit = { ...a, id: 'visit', time: '10:00', end_time: '14:00' }
  const child = { ...b, parent_item_id: 'visit' }
  const rows = railLayout([outside, visit, child], day, 100)
  assert.deepEqual(
    rows.map((r) => r.lane),
    [0, 1, 2],
  )
  assert.deepEqual(
    blocksFor([outside, visit, child], day, 1).map((r) => r.lane),
    [0, 1, 0],
  )
})
