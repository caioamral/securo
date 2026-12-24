import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight } from 'lucide-react'

import type { ReportCompositionItem } from '@/types'

interface Bar {
  kind: string
  value: number
  /** The class holds something a loan is taken off of. */
  partOnly: boolean
  items: ReportCompositionItem[]
}

/** What counts of an item: its value less what a loan and its asset cancel out (ADR 0229). */
const netOf = (item: ReportCompositionItem) => item.value - (item.offset ?? 0)

/** One bar per class, largest first, each with its items, largest first. */
function barsOf(items: ReportCompositionItem[]): Bar[] {
  const bars = new Map<string, Bar>()
  for (const item of items) {
    // A loan the asset covers whole is already in the asset's line.
    if (item.group === 'liabilities' && netOf(item) < 0.005) continue
    const kind = item.kind ?? 'other'
    const bar = bars.get(kind) ?? { kind, value: 0, partOnly: false, items: [] }
    bar.value += netOf(item)
    bar.partOnly ||= item.group === 'assets' && (item.offset ?? 0) > 0
    bar.items.push(item)
    bars.set(kind, bar)
  }
  for (const bar of bars.values()) bar.items.sort((a, b) => netOf(b) - netOf(a) || a.label.localeCompare(b.label))
  return [...bars.values()].sort((a, b) => b.value - a.value)
}

interface NetWorthBreakdownProps {
  composition: ReportCompositionItem[]
  /** Accounts and assets, before any debt. */
  gross: number
  liabilities: number
  netWorth: number
  money: (value: number) => string
  locale: string
}

/** The net worth as bars by class: what the person owns, a financed house by their
 *  own part of it, then the debts no asset answers for, down to the net worth. */
export function NetWorthBreakdown({ composition, gross, liabilities, netWorth, money, locale }: NetWorthBreakdownProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState<string | null>(null)

  const owned = barsOf(composition.filter((item) => item.group !== 'liabilities'))
  const debts = barsOf(composition.filter((item) => item.group === 'liabilities'))
  const offset = composition.reduce((sum, item) => sum + (item.group === 'liabilities' ? item.offset ?? 0 : 0), 0)
  const ownedTotal = gross - offset
  const debtTotal = liabilities - offset
  // Both lists on one scale, so a debt reads against what is owned.
  const scale = Math.max(ownedTotal, debtTotal)

  const list = (side: 'owned' | 'debts', bars: Bar[]) => (
    <ul className="space-y-2">
      {bars.map((bar) => {
        const id = `${side}-${bar.kind}`
        const isOpen = open === id
        const name = t(`reports.netWorthBars.kinds.${bar.kind}`)
        const label = bar.partOnly ? t('reports.netWorthBars.yourPart', { name }) : name
        const share = ownedTotal > 0 ? (bar.value / ownedTotal) * 100 : 0
        const width = scale > 0 ? (bar.value / scale) * 100 : 0
        return (
          <li key={id} className="space-y-1">
            <button
              type="button"
              className="flex w-full items-baseline justify-between gap-3 rounded text-left text-sm hover:bg-muted/50"
              aria-expanded={isOpen}
              onClick={() => setOpen(isOpen ? null : id)}
            >
              <span className="flex min-w-0 items-baseline gap-1 text-foreground">
                {isOpen
                  ? <ChevronDown className="h-3.5 w-3.5 shrink-0 self-start mt-[3px]" aria-hidden="true" />
                  : <ChevronRight className="h-3.5 w-3.5 shrink-0 self-start mt-[3px]" aria-hidden="true" />}
                <span className="min-w-0 break-words">{label}</span>
              </span>
              <span className="shrink-0 tabular-nums text-muted-foreground">
                <span className="text-foreground">{money(bar.value)}</span>
                {side === 'owned' && (
                  <> · {share.toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%</>
                )}
              </span>
            </button>
            <div className="h-1.5 rounded-full bg-muted" aria-hidden="true">
              <div
                className={`h-1.5 rounded-full ${side === 'owned' ? 'bg-primary' : 'bg-rose-500'}`}
                style={{ width: `${Math.min(100, Math.max(width, 0.5))}%` }}
              />
            </div>
            {isOpen && (
              <ul className="space-y-1 pl-5 pt-1 text-xs">
                {bar.items.map((item) => (
                  <li key={item.key} className="flex items-baseline justify-between gap-3">
                    <span className="min-w-0 flex-1">
                      <span className="block break-words text-foreground">{item.label}</span>
                      {item.group === 'assets' && (item.offset ?? 0) > 0 && (
                        <span className="block text-muted-foreground">
                          {t('reports.netWorthBars.worthLessDebt', { worth: money(item.value), debt: money(item.offset ?? 0) })}
                        </span>
                      )}
                    </span>
                    <span className="shrink-0 tabular-nums text-foreground">{money(netOf(item))}</span>
                  </li>
                ))}
              </ul>
            )}
          </li>
        )
      })}
    </ul>
  )

  const heading = (text: string, value: string) => (
    <div className="flex items-baseline justify-between gap-3 text-xs text-muted-foreground">
      <h3 className="font-semibold uppercase tracking-wide">{text}</h3>
      <span className="shrink-0 tabular-nums">{value}</span>
    </div>
  )

  return (
    <div className="space-y-4 px-4">
      {owned.length > 0 && (
        <div className="space-y-2">
          {heading(t('reports.netWorthBars.owned'), money(ownedTotal))}
          {list('owned', owned)}
        </div>
      )}
      {debts.length > 0 && (
        <div className="space-y-2 border-t border-border pt-3">
          {heading(t(offset > 0 ? 'reports.netWorthBars.otherDebts' : 'reports.netWorthBars.debts'), money(-debtTotal))}
          {list('debts', debts)}
        </div>
      )}
      <div className="flex items-baseline justify-between gap-3 border-t border-border pt-3 text-sm font-semibold text-foreground">
        <span>{t('reports.netWorth')}</span>
        <span className="shrink-0 tabular-nums">{money(netWorth)}</span>
      </div>
    </div>
  )
}
