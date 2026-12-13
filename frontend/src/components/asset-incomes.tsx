// What the holdings paid out (ADR 0139): dividends, interest on equity, fund
// income and coupons, read from the credits on the account they were paid
// into. Nothing here is typed by hand: a credit with the holding's ticker in
// its description is linked when the bank syncs.
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { assets } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { Skeleton } from '@/components/ui/skeleton'
import type { AssetIncomeItem } from '@/types'

const RECENT = 8

function isoDay(value: Date): string {
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${value.getFullYear()}-${month}-${day}`
}

/** The first day of the month a year back: the range the card reads. */
function yearBack(today = new Date()): string {
  return isoDay(new Date(today.getFullYear() - 1, today.getMonth(), 1))
}

function dayLabel(iso: string, locale: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { day: '2-digit', month: 'short', year: '2-digit' })
}

function IncomeRows({ items, money, locale }: { items: AssetIncomeItem[]; money: (item: AssetIncomeItem) => string; locale: string }) {
  const { t } = useTranslation()
  return (
    <ul className="divide-y divide-border/60">
      {items.map(item => (
        <li key={item.id} className="flex items-center justify-between gap-3 py-1.5 text-sm">
          <span className="min-w-0">
            <span className="tabular-nums text-muted-foreground">{dayLabel(item.date, locale)}</span>
            <span className="ml-2 font-medium text-foreground">{item.ticker ?? item.asset_name}</span>
            <span className="ml-2 text-xs text-muted-foreground">{t(`assets.incomes.kinds.${item.kind}`)}</span>
          </span>
          <span className={`tabular-nums ${Number(item.amount) < 0 ? 'text-muted-foreground' : 'text-foreground'}`}>{money(item)}</span>
        </li>
      ))}
    </ul>
  )
}

/** The Analysis tab's card: each holding's payouts over the last 12 months. */
export function AssetIncomesCard() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const [showAll, setShowAll] = useState(false)
  const start = yearBack()
  const { data, isLoading, isError } = useQuery({
    queryKey: ['assets', 'incomes', start],
    queryFn: () => assets.incomes({ start_date: start }),
  })
  const currency = data?.currency ?? 'BRL'
  const total = (value: string) => mask(formatCurrency(Number(value), currency, locale))
  const own = (item: AssetIncomeItem) =>
    mask(formatCurrency(Number(item.amount_primary ?? item.amount), item.amount_primary != null ? currency : item.currency, locale))
  const items = data?.items ?? []
  const shown = showAll ? items : items.slice(0, RECENT)

  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5">
      <div>
        <h2 className="text-base font-semibold text-foreground">{t('assets.incomes.title')}</h2>
        <p className="text-sm text-muted-foreground">{t('assets.incomes.hint')}</p>
      </div>
      {isLoading && <Skeleton className="h-32 w-full" />}
      {isError && <p className="text-sm text-destructive">{t('assets.analysis.failed')}</p>}
      {data && items.length === 0 && <p className="text-sm text-muted-foreground">{t('assets.incomes.none')}</p>}
      {data && items.length > 0 && (
        <>
          <dl>
            <dt className="text-xs text-muted-foreground">{t('assets.incomes.total')}</dt>
            <dd className="text-lg font-semibold tabular-nums text-foreground">{total(data.total)}</dd>
          </dl>
          <div className="grid gap-6 md:grid-cols-2">
            <div>
              <h3 className="mb-1 text-xs font-medium text-muted-foreground">{t('assets.incomes.byAsset')}</h3>
              <ul className="divide-y divide-border/60">
                {data.by_asset.map(row => (
                  <li key={row.asset_id} className="flex items-center justify-between gap-3 py-1.5 text-sm">
                    <span className="min-w-0 truncate">
                      <span className="font-medium text-foreground">{row.ticker ?? row.asset_name}</span>
                      <span className="ml-2 text-xs text-muted-foreground">{t('assets.incomes.payments', { n: row.count })}</span>
                    </span>
                    <span className="tabular-nums text-foreground">{total(row.total)}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <h3 className="mb-1 text-xs font-medium text-muted-foreground">{t('assets.incomes.recent')}</h3>
              <IncomeRows items={shown} money={own} locale={locale} />
              {items.length > RECENT && (
                <button
                  type="button"
                  className="mt-2 text-xs font-medium text-primary hover:underline"
                  onClick={() => setShowAll(value => !value)}
                >
                  {showAll ? t('assets.incomes.showLess') : t('assets.incomes.showAll', { n: items.length })}
                </button>
              )}
            </div>
          </div>
          {data.unconverted_currencies.length > 0 && (
            <p className="text-xs text-muted-foreground">
              {t('assets.incomes.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
            </p>
          )}
        </>
      )}
    </section>
  )
}

/** One holding's payouts, in its detail; nothing when it has none. */
export function AssetIncomesSection({ assetId }: { assetId: string }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const start = yearBack()
  const { data } = useQuery({
    queryKey: ['assets', 'incomes', start, assetId],
    queryFn: () => assets.incomes({ start_date: start, asset_id: assetId }),
  })
  if (!data || data.items.length === 0) return null
  const own = (item: AssetIncomeItem) => mask(formatCurrency(Number(item.amount), item.currency, locale))
  return (
    <div className="space-y-2 border-t border-border px-5 py-4">
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-semibold text-foreground">{t('assets.incomes.title')}</h3>
        <span className="text-sm tabular-nums text-muted-foreground">
          {t('assets.incomes.totalShort')} {mask(formatCurrency(Number(data.total), data.currency, locale))}
        </span>
      </div>
      <IncomeRows items={data.items} money={own} locale={locale} />
    </div>
  )
}
