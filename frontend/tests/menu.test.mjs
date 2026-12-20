import { test } from 'node:test'
import assert from 'node:assert/strict'
import { menuPosition } from '../src/utils/menu.ts'

test('short day menus open below the trigger when they fit', () => {
  const pos = menuPosition(
    { left: 42, top: 92, bottom: 128 },
    { windowWidth: 1280, windowHeight: 720 },
    4,
  )
  assert.equal(pos.above, false)
  assert.equal(pos.height, 176)
  assert.equal(pos.top, 133)
})
test('long day menus flip above the timeline and respect small screens', () => {
  const pos = menuPosition(
    { left: 8, top: 286, bottom: 326 },
    { windowWidth: 320, windowHeight: 568, statusBarHeight: 24, safeAreaInsets: { bottom: 20 } },
    731,
  )
  assert.ok(pos.above && pos.top >= 96 && pos.left >= 12 && pos.height <= 264)
  assert.ok(pos.top + pos.height + 12 < 286)
})
