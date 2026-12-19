import { test } from 'node:test'
import assert from 'node:assert/strict'
import { rebaseDraft, compareItems } from '../src/stores/draft.ts'

const a = { id: 'a', title: '公园', time: '12:00', date: '2030-01-01' }
const b = { id: 'b', title: '早餐', time: '08:30', date: '2030-01-01' }
const c = { id: 'c', title: '住宿', time: '15:00', date: '2030-01-02' }

test('independent edits and new remote items survive a rebase', () => {
  const mine = { ...a, title: '花园' }
  const theirs = { ...b, title: '早茶' }
  const result = rebaseDraft([a, b], [mine, b], [a, theirs, c])
  assert.deepEqual(result, { collisions: [], items: [theirs, mine, c] })
})
test('a remote change to a locally deleted item requires review', () => {
  const result = rebaseDraft([a, b], [b], [{ ...a, title: '花园' }, b])
  assert.deepEqual(result.collisions, ['公园'])
})
test('different changes to the same item require review', () => {
  const result = rebaseDraft([a], [{ ...a, title: '散步' }], [{ ...a, time: '15:00' }])
  assert.deepEqual(result.collisions, ['公园'])
})
test('deletions of the same item agree', () => {
  assert.deepEqual(rebaseDraft([a], [], []), { collisions: [], items: [] })
})
test('a refresh of derived data alone does not conflict', () => {
  const result = rebaseDraft([a], [{ ...a, title: '花园' }], [{ ...a, revision: 4, routes: [{}] }])
  assert.deepEqual(result.collisions, [])
  assert.equal(result.items[0].title, '花园')
})
test('manual ordering wins within a day', () => {
  const first = { ...a, sort_order: 0 }
  assert.deepEqual([b, c, first].sort(compareItems), [first, b, c])
})
