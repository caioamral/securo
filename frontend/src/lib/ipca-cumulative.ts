import type { MonthlyReturn } from '@/types'

/** The IPCA's cumulative change (percent) on each given day, joining the end of each month. */
export function ipcaCumulative(items: MonthlyReturn[], start: string, days: string[]): (number | null)[] {
  const known = items.filter(item => item.ipca != null)
  if (known.length === 0) return days.map(() => null)
  const anchors: { time: number; value: number }[] = [{ time: new Date(`${start}T00:00:00`).getTime(), value: 0 }]
  let factor = 1
  for (const item of known) {
    const first = new Date(`${item.month}T00:00:00`)
    const last = new Date(first.getFullYear(), first.getMonth() + 1, 0)
    if (last.getTime() <= anchors[0].time) continue
    factor *= 1 + (item.ipca as number) / 100
    anchors.push({ time: last.getTime(), value: (factor - 1) * 100 })
  }
  const lastAnchor = anchors[anchors.length - 1]
  return days.map(day => {
    const time = new Date(`${day}T00:00:00`).getTime()
    if (time > lastAnchor.time) return null
    for (let i = 1; i < anchors.length; i += 1) {
      if (time <= anchors[i].time) {
        const a = anchors[i - 1]
        const b = anchors[i]
        return a.value + ((b.value - a.value) * (time - a.time)) / (b.time - a.time)
      }
    }
    return null
  })
}
