export type Snapshot = { day: string; values: Record<string, number> }
export type Line = { name: string; points: { day: string; value: number }[] }

/** One line for everything, or one per broker, counting only the accounts that are switched on. */
export function linesFor(history: Snapshot[], accounts: { id: string; broker: string; on: boolean }[], byBroker: boolean): Line[] {
  const on = accounts.filter((a) => a.on)
  const names = byBroker ? [...new Set(on.map((a) => a.broker))] : ['Total']
  return names.map((name) => {
    const ids = on.filter((a) => !byBroker || a.broker === name).map((a) => a.id)
    // A day that is missing one of the accounts would look like a sudden drop, so carry its last value forward.
    const last: Record<string, number> = {}
    const points = history.map((h) => {
      for (const id of ids) if (h.values[id] !== undefined) last[id] = h.values[id]
      return { day: h.day, value: ids.reduce((sum, id) => sum + (last[id] ?? 0), 0) }
    })
    return { name, points }
  })
}

export function place(lines: Line[], width: number, height: number) {
  const all = lines.flatMap((l) => l.points)
  const time = (d: string) => Date.parse(d + 'T00:00:00Z')
  const t0 = Math.min(...all.map((p) => time(p.day))), t1 = Math.max(...all.map((p) => time(p.day)))
  const lo = Math.min(...all.map((p) => p.value)), hi = Math.max(...all.map((p) => p.value))
  const pad = 8
  return lines.map((l) => ({
    name: l.name,
    points: l.points.map((p) => ({
      x: t1 === t0 ? width - pad : pad / 2 + ((time(p.day) - t0) / (t1 - t0)) * (width - pad * 1.5),
      y: hi === lo ? height / 2 : pad + (1 - (p.value - lo) / (hi - lo)) * (height - pad * 2),
    })),
  }))
}
