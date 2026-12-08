// Same palette order for the bar and its legend.
const COLORS = ['#a5a1f0', '#a8e6c9', '#f5c98b', '#f2a7b5', '#9ccbf0', '#d6c2a8']

export interface CategorySlice {
  name: string
  value: number
}

/** A total, a figure that goes with it, and what it is made of by category:
 *  the card the subscriptions and the installments share. */
export function CategoryBreakdownCard({
  label,
  total,
  chip,
  noteLabel,
  note,
  slices,
  money,
}: {
  label: string
  /** The headline, already formatted. */
  total: string
  chip: string
  noteLabel: string
  note: string
  slices: CategorySlice[]
  money: (value: number) => string
}) {
  const sum = slices.reduce((s, c) => s + c.value, 0)
  return (
    <div className="rounded-xl border border-border bg-card p-5 space-y-4">
      <div>
        <p className="text-sm text-muted-foreground">{label}</p>
        <p className="text-4xl font-bold tabular-nums">{total}</p>
        <span className="mt-2 inline-block rounded-full border border-border px-2 py-0.5 text-xs font-medium">
          {chip}
        </span>
      </div>
      <div className="rounded-lg bg-muted/60 p-3">
        <p className="text-xs text-muted-foreground">{noteLabel}</p>
        <p className="text-xl font-semibold tabular-nums">{note}</p>
      </div>
      {sum > 0 && (
        <div className="space-y-2">
          <div className="flex h-3 overflow-hidden rounded-full border border-border">
            {slices.map((c, n) => (
              <div key={c.name} style={{ width: `${(c.value / sum) * 100}%`, background: COLORS[n % COLORS.length] }} />
            ))}
          </div>
          {slices.map((c, n) => (
            <div key={c.name} className="flex items-center justify-between text-sm">
              <span className="flex items-center gap-2">
                <span className="h-3 w-3 rounded-sm" style={{ background: COLORS[n % COLORS.length] }} />
                {c.name}
              </span>
              <span className="font-medium tabular-nums">{money(c.value)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
