import { test } from 'node:test'
import assert from 'node:assert/strict'
import { initialSection, legacySection, sections, workspacePath } from '../src/stores/sections.ts'

test('trip overview follows planning, which is still the default', () => {
  assert.deepEqual(
    sections.map((s) => s.id),
    ['plan', 'overview', 'expenses', 'checklist', 'attachments'],
  )
  for (const s of sections) assert.equal(initialSection(s.id), s.id)
  assert.equal(initialSection('unknown'), 'plan')
  assert.equal(initialSection(), 'plan')
})

test('old details URLs preserve their tab mapping', () => {
  assert.deepEqual([undefined, '0', '1', '2', 'invalid'].map(legacySection), [
    'expenses',
    'expenses',
    'checklist',
    'attachments',
    'expenses',
  ])
})

test('switching sections retains the trip and drops one-time owner and edit parameters', () => {
  const path = '#/pages-trip/workspace?slug=%25E5%25A4%25A7-trip'
  const files = workspacePath(path + '&item=123&tab=0', 'attachments', 'B & A')
  assert.equal(files, path + '&section=attachments&owner=B+%26+A')
  assert.equal(workspacePath(files, 'overview'), path + '&section=overview')
  const expenses = workspacePath(files, 'expenses')
  assert.equal(expenses, path + '&section=expenses')
  assert.equal(workspacePath(expenses, 'plan'), path)
})
