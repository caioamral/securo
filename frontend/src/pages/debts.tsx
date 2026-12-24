import { useContext, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { PageHeader } from '@/components/page-header'
import { CardBillsOverview } from '@/components/card-bills-overview'
import { InstallmentsOverview } from '@/components/installments-overview'
import { NumberHistoryButton } from '@/components/number-history-button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { OrderToggle, type Order } from '@/components/order-toggle'
import { LoadingRegion, SkeletonReport } from '@/components/loading-skeleton'
import { ScopeSelect, type Scope } from '@/components/reports/scope-select'
import { WorkspaceContext, useHasModule } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { recurring as forecastApi } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import type { DebtCostPart, DebtItem, DebtOverview } from '@/types'

function asDate(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d)
}

const DEBTS_TABS = ['overview', 'bills', 'installments']

/**
 * Everything owed (ADR 0126): debts that cost interest apart from bills and
 * installments. The card bills and the installment purchases open in tabs
 * here (they read the recurring module's data), the open tab kept in the URL.
 */
export default function DebtsPage() {
  const { t } = useTranslation()
  const hasModule = useHasModule()
  const showCardTabs = hasModule('recurring')
  const [searchParams, setSearchParams] = useSearchParams()
  const requested = searchParams.get('tab') ?? ''
  const tab = showCardTabs && DEBTS_TABS.includes(requested) ? requested : 'overview'
  const [scope, setScope] = useState<Scope>('all')
  const onOverview = tab === 'overview'

  return (
    <div className="space-y-6" data-testid="debts-page">
      <PageHeader section={t('nav.groupAccounts')} title={t('debts.title')} />
      <Tabs
        value={tab}
        onValueChange={(value) => setSearchParams(value === 'overview' ? {} : { tab: value }, { replace: true })}
        className="gap-4"
      >
        {showCardTabs && (
          <TabsList>
            <TabsTrigger value="overview" className="sm:px-4">{t('debts.tabOverview')}</TabsTrigger>
            <TabsTrigger value="bills" className="sm:px-4">{t('recurringOverview.tabBills')}</TabsTrigger>
            <TabsTrigger value="installments" className="sm:px-4">{t('recurringOverview.tabInstallments')}</TabsTrigger>
          </TabsList>
        )}
        {onOverview && <p className="max-w-3xl text-sm text-muted-foreground">{t('debts.intro')}</p>}
        <div className="flex flex-wrap items-center gap-3">
          <ScopeSelect value={scope} onChange={setScope} />
          {scope !== 'all' && (
            <p
              className="rounded-lg border border-amber-300/60 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-950/40 dark:text-amber-200"
              data-testid="debts-scope-note"
            >
              {t(onOverview
                ? (scope === 'mine' ? 'debts.scopeMineNote' : 'debts.scopeOthersNote')
                : (scope === 'mine' ? 'recurringOverview.scopeMineNote' : 'recurringOverview.scopeOthersNote'))}
            </p>
          )}
        </div>
        <TabsContent value="overview" className="space-y-6">
          <div className="flex justify-end">
            <NumberHistoryButton view="get_debt_overview" scope={scope} />
          </div>
          <DebtsOverviewTab scope={scope} />
        </TabsContent>
        {showCardTabs && (
          <>
            <TabsContent value="bills">
              <div className="max-w-4xl">
                <div className="flex justify-end">
                  <NumberHistoryButton view="get_card_bills" scope={scope} />
                </div>
                <CardBillsOverview scope={scope} />
              </div>
            </TabsContent>
            <TabsContent value="installments">
              <div className="max-w-2xl">
                <div className="flex justify-end">
                  <NumberHistoryButton view="get_installments" scope={scope} />
                </div>
                <InstallmentsOverview scope={scope} />
              </div>
            </TabsContent>
          </>
        )}
      </Tabs>
    </div>
  )
}

/** The debts overview, read only while its tab is open. */
function DebtsOverviewTab({ scope }: { scope: Scope }) {
  const { t } = useTranslation()
  const current = useContext(WorkspaceContext)?.current
  const { data, isLoading, isError } = useQuery({
    queryKey: ['debts', current?.id, scope],
    queryFn: () => forecastApi.debts(scope),
    placeholderData: keepPreviousData,
  })

  return (
    <>
      {isLoading && (
        <LoadingRegion testId="debts-loading">
          <SkeletonReport />
        </LoadingRegion>
      )}
      {isError && <p className="text-sm text-destructive">{t('debts.error')}</p>}
      {data && <DebtsView data={data} />}
    </>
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
  const [costOpen, setCostOpen] = useState(false)
  const [order, setOrder] = useState<Order>('default')
  const s = data.summary
  const contracts = data.contracts ?? []
  const costParts = data.monthly_cost_parts ?? []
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
        <Stat
          label={t('debts.monthlyCost')}
          value={money(s.monthly_cost)}
          note={t('debts.monthlyCostNote')}
          testId="debts-monthly"
          onOpen={costParts.length > 0 ? () => setCostOpen(true) : undefined}
          openLabel={t('debts.costSee')}
        />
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

      <OrderToggle value={order} onChange={setOrder} testId="debts-order" />
      <Block
        title={t('debts.withInterest')}
        hint={t('debts.withInterestHint')}
        total={money(interestTotal)}
        items={ordered(data.with_interest, order)}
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
          items={ordered(contracts, order)}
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
        items={ordered(data.without_interest, order)}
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
      <CostPanel open={costOpen} onOpenChange={setCostOpen} parts={costParts} total={s.monthly_cost} money={money} />
      {data.unconverted_currencies.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {t('debts.unconverted', { currencies: data.unconverted_currencies.join(', ') })}
        </p>
      )}
    </>
  )
}

function Stat({
  label, value, note, testId, onOpen, openLabel,
}: {
  label: string
  value: string
  note: string
  testId: string
  /** Opens the breakdown of the number, when it has one. */
  onOpen?: () => void
  openLabel?: string
}) {
  return (
    <div className="rounded-xl border border-border bg-card p-4 shadow-sm" data-testid={testId}>
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      <p className="mt-1 text-xs text-muted-foreground">{note}</p>
      {onOpen && (
        <button type="button" onClick={onOpen} className="mt-2 text-xs font-medium text-primary hover:underline">
          {openLabel}
        </button>
      )}
    </div>
  )
}

const COST_GROUPS: DebtCostPart['group'][] = ['loans', 'contracts', 'installments']

/** The monthly cost item by item, by kind, in a panel at the side. */
function CostPanel({
  open, onOpenChange, parts, total, money,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  parts: DebtCostPart[]
  total: string
  money: (v: string | null | undefined) => string
}) {
  const { t } = useTranslation()
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        data-testid="debts-cost-panel"
        className="inset-y-0 start-auto end-0 top-0 left-auto h-full max-w-md translate-x-0 translate-y-0 content-start overflow-y-auto rounded-none border-s sm:max-w-md"
      >
        <DialogHeader>
          <DialogTitle>{t('debts.costTitle')}</DialogTitle>
          <DialogDescription>{t('debts.costHint')}</DialogDescription>
        </DialogHeader>
        {COST_GROUPS.map((group) => {
          const rows = parts.filter((p) => p.group === group)
          if (rows.length === 0) return null
          const subtotal = rows.reduce((sum, p) => sum + Number(p.amount), 0)
          return (
            <section key={group} data-testid={`debts-cost-${group}`}>
              <div className="flex items-baseline justify-between gap-2 border-b border-border pb-1">
                <h3 className="text-sm font-semibold">{t(`debts.costGroup.${group}`)}</h3>
                <span className="text-sm font-semibold tabular-nums">{money(subtotal.toFixed(2))}</span>
              </div>
              <ul className="divide-y divide-border">
                {rows.map((p, index) => (
                  <li key={`${p.name}:${index}`} className="flex items-baseline justify-between gap-3 py-1.5 text-sm">
                    {p.account_id && group !== 'installments' ? (
                      <Link to={`/accounts/${p.account_id}`} className="min-w-0 truncate hover:underline">
                        {p.name}
                      </Link>
                    ) : (
                      <span className="min-w-0 truncate">{p.name}</span>
                    )}
                    <span className="shrink-0 tabular-nums">{money(p.amount)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )
        })}
        <div className="flex items-baseline justify-between border-t border-border pt-3 text-sm font-semibold">
          <span>{t('debts.costTotal')}</span>
          <span className="tabular-nums" data-testid="debts-cost-total">{money(total)}</span>
        </div>
      </DialogContent>
    </Dialog>
  )
}

/** The debts of a block by next due date (the ones with none last) or by balance, largest first. */
function ordered(items: DebtItem[], order: Order): DebtItem[] {
  if (order === 'default') return items
  const due = (i: DebtItem) => i.next_payment_date ?? '9999-12-31'
  return [...items].sort((a, b) =>
    order === 'date' ? due(a).localeCompare(due(b)) || Number(b.balance) - Number(a.balance) : Number(b.balance) - Number(a.balance))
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
  if (item.others && item.others.length > 0 && item.mine_balance != null && item.others_balance != null) {
    details.push(
      t('debts.splitParts', { mine: money(item.mine_balance), names: item.others.join(', '), others: money(item.others_balance) }),
    )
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
