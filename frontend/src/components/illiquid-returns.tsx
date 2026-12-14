// The Analysis tab's illiquid assets (ADR 0143): each property, asset being
// paid off or fund paid by capital calls, with the return of its money over
// the time it was held, next to the same money in the CDI or the IPCA.
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { assets } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { Skeleton } from '@/components/ui/skeleton'
import { Segmented } from '@/components/segmented'
import { Button } from '@/components/ui/button'
import { AssetReceivedDialog } from '@/components/asset-received-dialog'
import { useWorkspace } from '@/contexts/workspace-context'
import type { IlliquidReturn } from '@/types'

type Index = 'cdi' | 'ipca'

function dayLabel(iso: string, locale: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { day: '2-digit', month: 'short', year: 'numeric' })
}

function pct(value: number | null | undefined, locale: string): string {
  if (value == null) return '—'
  const text = value.toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return `${value > 0 ? '+' : ''}${text}%`
}

const DAYS_IN_YEAR = 365

/** Held for less than a year, from its first payment to its last day. */
function isShortHold(start: string | null | undefined, end: string | null | undefined): boolean {
  if (!start || !end) return false
  const days = (Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)) / 86_400_000
  return Number.isFinite(days) && days < DAYS_IN_YEAR
}

function tone(value: number): string {
  if (value > 0) return 'text-emerald-600 dark:text-emerald-400'
  if (value < 0) return 'text-rose-600 dark:text-rose-400'
  return 'text-foreground'
}

function IlliquidCard({ item, index }: { item: IlliquidReturn; index: Index }) {
  const { t } = useTranslation()
  const { canWrite } = useWorkspace()
  const [marking, setMarking] = useState(false)
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const money = (value: string | number | null | undefined) =>
    value == null ? '—' : mask(formatCurrency(Number(value), item.currency, locale))
  const bench = item[index]
  const indexName = index === 'cdi' ? 'CDI' : 'IPCA'
  const gap = bench ? Number(item.value) - Number(bench.value) : null
  const sold = item.status === 'realized'
  // A rate a year read off a few months is the index's own rate, not what the
  // money returned so far: under a year, the return over the period leads.
  const short = isShortHold(item.start_date, item.end_date)
  const ownReturn = short ? item.return_total : item.return_annual
  const benchReturn = short ? bench?.return_total : bench?.return_annual
  const returnLabel = t(short ? 'assets.analysis.illiquid.inPeriod' : 'assets.analysis.illiquid.perYear')

  return (
    <article className="space-y-3 rounded-lg border border-border p-4">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="truncate text-sm font-semibold text-foreground">{item.name}</h3>
          <p className="text-xs text-muted-foreground">
            {t(`assets.classes.${item.asset_class}`)}
            {item.start_date && <> · {t('assets.analysis.illiquid.since', { date: dayLabel(item.start_date, locale) })}</>}
          </p>
        </div>
        <span className="rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground">
          {t(`assets.analysis.illiquid.status.${item.status}`)}
        </span>
      </header>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
        <div>
          <dt className="text-xs text-muted-foreground">{t('assets.analysis.illiquid.paidIn')}</dt>
          <dd className="tabular-nums text-foreground">{money(item.paid_in)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t('assets.analysis.illiquid.received')}</dt>
          <dd className="tabular-nums text-foreground">{Number(item.received) ? money(item.received) : '—'}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">
            {t(sold ? 'assets.analysis.illiquid.soldFor' : 'assets.analysis.illiquid.value')}
          </dt>
          <dd className="tabular-nums text-foreground">{money(item.value)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t('assets.analysis.illiquid.result')}</dt>
          <dd className={`tabular-nums ${tone(Number(item.result))}`}>{money(item.result)}</dd>
        </div>
      </dl>
      <div className="grid grid-cols-2 gap-x-4 rounded-md bg-muted/40 px-3 py-2 text-sm">
        <div>
          <p className="text-xs text-muted-foreground">{returnLabel}</p>
          <p className="font-semibold tabular-nums text-foreground">{pct(ownReturn, locale)}</p>
        </div>
        <div>
          <p className="text-xs text-muted-foreground">{t('assets.analysis.illiquid.sameMoney', { index: indexName })}</p>
          {bench ? (
            <>
              <p className="font-semibold tabular-nums text-foreground">{pct(benchReturn, locale)}</p>
              <p className="text-xs tabular-nums text-muted-foreground">
                {t(sold ? 'assets.analysis.illiquid.wouldHaveBeen' : 'assets.analysis.illiquid.wouldBe', {
                  amount: money(bench.value),
                })}
              </p>
            </>
          ) : (
            <p className="font-semibold text-muted-foreground">—</p>
          )}
        </div>
      </div>
      {gap != null && (
        <p className="text-xs text-muted-foreground">
          {t('assets.analysis.illiquid.gap', { index: indexName })}{' '}
          <span className={`font-medium tabular-nums ${tone(gap)}`}>{money(gap)}</span>
        </p>
      )}
      {item.valuation_method === 'contributions' && (item.group_quotas != null || item.distributions > 0 || canWrite) && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
          <p>
            {item.group_quotas != null && t('assets.analysis.illiquid.quotasDrawn', { drawn: item.distributions, total: item.group_quotas })}
            {item.held_quotas != null && <> · {t('assets.analysis.illiquid.heldShare', { held: Number(item.held_quotas).toLocaleString(locale) })}</>}
          </p>
          {canWrite && (
            <Button size="sm" variant="outline" onClick={() => setMarking(true)}>
              {t('assets.analysis.illiquid.markReceived')}
            </Button>
          )}
          <AssetReceivedDialog assetId={item.asset_id} name={item.name} open={marking} onOpenChange={setMarking} />
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        {item.valuation_method === 'contributions'
          ? t('assets.analysis.illiquid.valuedAtPaid')
          : item.valued_on
            ? t('assets.analysis.illiquid.valuedOn', { date: dayLabel(item.valued_on, locale) })
            : null}
        {item.asset_class === 'real_estate' && <> {t('assets.analysis.illiquid.loanApart')}</>}
      </p>
    </article>
  )
}

export function IlliquidReturnsCard() {
  const { t } = useTranslation()
  const [index, setIndex] = useState<Index>('cdi')
  const { data, isLoading, isError } = useQuery({
    queryKey: ['assets', 'analysis', 'illiquid-returns'],
    queryFn: () => assets.analysisIlliquidReturns(),
  })
  const available = index === 'cdi' ? data?.cdi_available : data?.ipca_available

  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-foreground">{t('assets.analysis.illiquid.title')}</h2>
          <p className="text-sm text-muted-foreground">{t('assets.analysis.illiquid.hint')}</p>
        </div>
        <Segmented
          label={`${t('assets.analysis.illiquid.title')}: ${t('assets.analysis.compareWith')}`}
          value={index}
          onChange={setIndex}
          options={[
            { value: 'cdi' as Index, label: 'CDI' },
            { value: 'ipca' as Index, label: 'IPCA' },
          ]}
        />
      </div>
      {isLoading && <Skeleton className="h-40 w-full" />}
      {isError && <p className="text-sm text-destructive">{t('assets.analysis.failed')}</p>}
      {data && data.items.length === 0 && (
        <p className="text-sm text-muted-foreground">{t('assets.analysis.illiquid.none')}</p>
      )}
      {data && data.items.length > 0 && (
        <>
          {!available && (
            <p className="text-xs text-muted-foreground">
              {t('assets.analysis.illiquid.indexUnavailable', { index: index === 'cdi' ? 'CDI' : 'IPCA' })}
            </p>
          )}
          <div className="grid gap-3 md:grid-cols-2">
            {data.items.map(item => (
              <IlliquidCard key={item.asset_id} item={item} index={index} />
            ))}
          </div>
          <p className="text-xs text-muted-foreground">{t('assets.analysis.illiquid.howItCompares')}</p>
        </>
      )}
    </section>
  )
}
