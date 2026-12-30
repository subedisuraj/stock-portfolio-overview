export type Sort<K extends string> = { by: K | null; dir: 1 | -1 }

/** First tap: that column's first order. Second: reversed. Third: back to normal. */
export function nextSort<K extends string>(now: Sort<K>, by: K, first: 1 | -1): Sort<K> {
  if (now.by !== by) return { by, dir: first }
  if (now.dir === first) return { by, dir: first === 1 ? -1 : 1 }
  return { by: null, dir: 1 }
}

/** Rows with no value always go last, whichever way the column is sorted. */
export function sortRows<T, K extends string>(rows: T[], sort: Sort<K>, value: (row: T, by: K) => string | number | null): T[] {
  const { by, dir } = sort
  if (by === null) return rows
  return rows.slice().sort((a, b) => {
    const x = value(a, by), y = value(b, by)
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1
    return (x < y ? -1 : x > y ? 1 : 0) * dir
  })
}
