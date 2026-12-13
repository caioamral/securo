import { useContext } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { PageHeader } from '@/components/page-header'
import { LoadingRegion, SkeletonReport } from '@/components/loading-skeleton'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { recurring as forecastApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import type { DebtItem, DebtOverview } from '@/types'

function asDate(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d)
}

/** Everything owed (ADR 0126): debts that cost interest apart from bills and installments. */
export default function DebtsPage() {
  const { t } = useTranslation()
  const current = useContext(WorkspaceContext)?.current
  const { data, isLoading, isError } = useQuery({
    queryKey: ['debts', current?.id],
    queryFn: () => forecastApi.debts(),
  })

  return (
    <div className="space-y-6" data-testid="debts-page">
      <PageHeader section={t('nav.groupAccounts')} title={t('debts.title')} />
      <p className="max-w-3xl text-sm text-muted-foreground">{t('debts.intro')}</p>
      {isLoading && (
        <LoadingRegion testId="debts-loading">
          <SkeletonReport />
        </LoadingRegion>
      )}
      {isError && <p className="text-sm text-destructive">{t('debts.error')}</p>}
      {data && <DebtsView data={data} />}
    </div>
  )
}

function DebtsView({ data }: { data: DebtOverview }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const money = (v: string | null | undefined) => mask(formatCurrency(Number(v ?? 0), data.currency, locale))
  const day = (iso: string) => asDate(iso).toLocaleDateString(dateLocale, { day: 'numeric', month: 'short', year: 'numeric' })
  const percent = (v: string) =>
    new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1 }).format(Number(v))
  const s = data.summary
  const contracts = data.contracts ?? []
  const interestTotal = (Number(s.total_debt) - Number(s.total_contracts ?? 0)).toFixed(2)

  if (data.with_interest.length === 0 && data.without_interest.length === 0 && contracts.length === 0) {
    return (
      <p className="rounded-xl border border-border bg-card py-10 text-center text-sm text-muted-foreground" data-testid="debts-empty">
        {t('debts.empty')}
      </p>
    )
  }

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label={t('debts.totalDebt')} value={money(s.total_debt)} note={t('debts.totalDebtNote')} testId="debts-total" />
        <Stat label={t('debts.monthlyCost')} value={money(s.monthly_cost)} note={t('debts.monthlyCostNote')} testId="debts-monthly" />
        <Stat
          label={t('debts.incomeShare')}
          value={s.income_share != null ? percent(s.income_share) : '—'}
          note={
            s.average_income != null
              ? t('debts.incomeShareNote', { income: money(s.average_income) })
              : t('debts.noIncome')
          }
          testId="debts-income-share"
        />
        <Stat
          label={t('debts.interestNext12m')}
          value={money(s.interest_next_12m)}
          note={`${t('debts.interestPaid12m', { amount: money(s.interest_paid_12m) })}${
            s.interest_next_12m_estimated ? ` · ${t('debts.estimated')}` : ''
          }`}
          testId="debts-interest"
        />
      </div>
      {s.debt_free_on && (
        <p className="text-sm text-muted-foreground" data-testid="debts-free-on">
          {s.debt_free_on_partial
            ? t('debts.debtFreeOnPartial', { date: day(s.debt_free_on) })
            : t('debts.debtFreeOn', { date: day(s.debt_free_on) })}
        </p>
      )}

      <Block
        title={t('debts.withInterest')}
        hint={t('debts.withInterestHint')}
        total={money(interestTotal)}
        items={data.with_interest}
        empty={t('debts.noInterestDebt')}
        money={money}
        day={day}
        percent={percent}
        testId="debts-with-interest"
      />
      {contracts.length > 0 && (
        <Block
          title={t('debts.contracts')}
          hint={t('debts.contractsHint')}
          total={money(s.total_contracts)}
          items={contracts}
          empty=""
          money={money}
          day={day}
          percent={percent}
          testId="debts-contracts"
        />
      )}
      <Block
        title={t('debts.withoutInterest')}
        hint={t('debts.withoutInterestHint')}
        total={money(s.total_commitments)}
        items={data.without_interest}
        empty={t('debts.noCommitments')}
        money={money}
        day={day}
        percent={percent}
        testId="debts-without-interest"
      />

      <div className="flex items-center justify-between rounded-xl border border-border bg-card px-5 py-3 text-sm" data-testid="debts-grand-total">
        <span className="font-medium">{t('debts.grandTotal')}</span>
        <span className="font-semibold tabular-nums">{money(s.grand_total)}</span>
      </div>
      {data.unconverted_currencies.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {t('debts.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
        </p>
      )}
    </>
  )
}

function Stat({ label, value, note, testId }: { label: string; value: string; note: string; testId: string }) {
  return (
    <div className="rounded-xl border border-border bg-card p-4 shadow-sm" data-testid={testId}>
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      <p className="mt-1 text-xs text-muted-foreground">{note}</p>
    </div>
  )
}

interface BlockProps {
  title: string
  hint: string
  total: string
  items: DebtItem[]
  empty: string
  money: (v: string | null | undefined) => string
  day: (iso: string) => string
  percent: (v: string) => string
  testId: string
}

function Block({ title, hint, total, items, empty, money, day, percent, testId }: BlockProps) {
  return (
    <section className="rounded-xl border border-border bg-card p-5 shadow-sm" data-testid={testId}>
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold">{title}</h2>
          <p className="text-xs text-muted-foreground">{hint}</p>
        </div>
        <span className="text-lg font-semibold tabular-nums">{total}</span>
      </div>
      {items.length === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="divide-y divide-border">
          {items.map((item, index) => (
            <Row key={`${item.kind}:${item.account_id ?? ''}:${item.name}:${index}`} item={item} money={money} day={day} percent={percent} />
          ))}
        </ul>
      )}
    </section>
  )
}

function Row({
  item,
  money,
  day,
  percent,
}: {
  item: DebtItem
  money: (v: string | null | undefined) => string
  day: (iso: string) => string
  percent: (v: string) => string
}) {
  const { t } = useTranslation()
  const informal = item.kind === 'loan' && item.interest_rate != null && Number(item.interest_rate) === 0
  const kindLabel = informal ? t('debts.kind.informal') : t(`debts.kind.${item.kind}`)
  const details: string[] = []
  if (item.monthly_payment) details.push(t('debts.monthly', { amount: money(item.monthly_payment) }))
  if (item.interest_rate != null && Number(item.interest_rate) > 0) {
    details.push(
      t('debts.rate', {
        rate: Number(item.interest_rate).toLocaleString(undefined, { maximumFractionDigits: 4 }),
        period: t(`debts.ratePeriod.${item.rate_period ?? 'monthly'}`),
      }),
    )
  }
  if (Number(item.interest_paid_12m) > 0) {
    details.push(
      t(item.interest_paid_estimated ? 'debts.interestPaidEstimated' : 'debts.interestPaid', {
        amount: money(item.interest_paid_12m),
      }),
    )
  }
  if (item.interest_remaining && Number(item.interest_remaining) > 0) {
    details.push(t('debts.interestRemaining', { amount: money(item.interest_remaining) }))
    if (item.index) details.push(t('debts.indexNote', { index: t(`accounts.loanIndexes.${item.index}`) }))
  }
  if (
    item.kind === 'contract' && item.next_payment && item.next_payment_date &&
    Number(item.next_payment) !== Number(item.monthly_payment ?? 0)
  ) {
    details.push(t('debts.nextPayment', { amount: money(item.next_payment), date: day(item.next_payment_date) }))
  }
  if (item.unscheduled && Number(item.unscheduled) > 0) {
    details.push(t('debts.unscheduled', { amount: money(item.unscheduled) }))
  }
  if (item.remaining_installments != null && item.total_installments != null) {
    details.push(t('debts.installmentsLeft', { left: item.remaining_installments, total: item.total_installments }))
  }

  let when: string | null = null
  if (item.kind === 'card_bill' && item.payoff_date) when = t('debts.dueOn', { date: day(item.payoff_date) })
  else if (item.payoff_date) when = t('debts.endsOn', { date: day(item.payoff_date) })
  else if (item.open_since) when = t('debts.openSince', { date: day(item.open_since) })
  else if (item.open_ended) when = t('debts.noEnd')

  const name = item.account_id && item.kind !== 'installments' ? (
    <Link to={`/accounts/${item.account_id}`} className="font-medium hover:underline">
      {item.name}
    </Link>
  ) : (
    <span className="font-medium">{item.name}</span>
  )

  return (
    <li className="flex flex-col gap-1 py-3" data-testid="debt-row">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex min-w-0 items-baseline gap-2">
          {name}
          <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">{kindLabel}</span>
        </div>
        {item.balance_unknown ? (
          <span className="text-sm text-muted-foreground">{t('debts.balanceUnknown')}</span>
        ) : (
          <span className="font-semibold tabular-nums">{money(item.balance)}</span>
        )}
      </div>
      {(details.length > 0 || when) && (
        <p className="text-xs text-muted-foreground">{[...details, when].filter(Boolean).join(' · ')}</p>
      )}
      {item.progress != null && (
        <div className="flex items-center gap-2">
          <div
            className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted"
            role="progressbar"
            aria-label={t('debts.progress')}
            aria-valuenow={Math.round(Number(item.progress) * 100)}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div className="h-full rounded-full bg-primary" style={{ width: `${Number(item.progress) * 100}%` }} />
          </div>
          <span className="text-[11px] tabular-nums text-muted-foreground">{percent(item.progress)}</span>
        </div>
      )}
      {item.missing_terms.length > 0 && item.account_id && (
        <p className="text-xs text-amber-600 dark:text-amber-400">
          {t('debts.missingTerms')}{' '}
          <Link to={`/accounts/${item.account_id}`} className="font-medium underline">
            {t('debts.fillTerms')}
          </Link>
        </p>
      )}
    </li>
  )
}
