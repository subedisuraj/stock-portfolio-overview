import assert from 'node:assert/strict'
import { test } from 'node:test'
import { linesFor, place, type Snapshot } from './chart.ts'
import { day, percent, price, shareCount, signed, span, tone, usd } from './format.ts'
import { nextSort, sortRows, type Sort } from './sort.ts'

test('money keeps its sign and never shows minus zero', () => {
  assert.equal(signed(-1234.4), '−$1,234')
  assert.equal(signed(56789), '+$56,789')
  assert.equal(signed(-0.3), '$0')
  assert.equal(usd(654321.2), '$654,321')
  assert.equal(usd(-0.2), '$0')
  assert.equal(signed(null), '–')
  assert.equal(price(123.456), '$123.46')
  assert.equal(percent(-0.0634), '−6.3%')
  assert.equal(percent(2.11), '+211%')
  assert.equal(percent(0.9994), '+99.9%')
  assert.equal(tone(0.2), 'dim')
})

test('dates show the year only when it is not this year', () => {
  assert.equal(day('2026-12-15', 2026), 'Dec 15')
  assert.equal(day('2025-12-15', 2026), 'Dec 15, 2025')
  assert.equal(span('YTD', 2026), '2026 so far')
  assert.equal(shareCount(1), '1 share')
  assert.equal(shareCount(0.0045), 'under 0.01 shares')
})

test('sorting cycles first order, reversed, normal', () => {
  let s: Sort<'a' | 'b'> = { by: null, dir: 1 }
  s = nextSort(s, 'a', -1); assert.deepEqual(s, { by: 'a', dir: -1 })
  s = nextSort(s, 'a', -1); assert.deepEqual(s, { by: 'a', dir: 1 })
  s = nextSort(s, 'a', -1); assert.deepEqual(s, { by: null, dir: 1 })
  s = nextSort({ by: 'a', dir: 1 }, 'b', 1); assert.deepEqual(s, { by: 'b', dir: 1 })
})

test('rows with no value stay last both ways', () => {
  const rows = [{ v: null }, { v: 2 }, { v: null }, { v: 5 }]
  const by = (dir: 1 | -1) => sortRows(rows, { by: 'v', dir }, (r) => r.v).map((r) => r.v)
  assert.deepEqual(by(1), [2, 5, null, null])
  assert.deepEqual(by(-1), [5, 2, null, null])
})

test('chart follows the chosen accounts and bridges a missed account', () => {
  const accounts = [{ id: 'a', broker: 'R', on: true }, { id: 'b', broker: 'F', on: true }, { id: 'c', broker: 'F', on: false }]
  const history: Snapshot[] = [{ day: '2026-12-29', values: { a: 10, b: 20, c: 99 } }, { day: '2026-12-30', values: { a: 12 } }]
  assert.deepEqual(linesFor(history, accounts, false)[0].points.map((p) => p.value), [30, 32])
  assert.deepEqual(linesFor(history, accounts, true).map((l) => l.name), ['R', 'F'])
  const one = place(linesFor(history.slice(0, 1), accounts, false), 350, 96)[0].points[0]
  assert.ok(Number.isFinite(one.x) && Number.isFinite(one.y))
})
