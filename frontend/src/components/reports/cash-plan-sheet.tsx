import { useTranslation } from 'react-i18next'

import { cn } from '@/lib/utils'
import type { CashPlan, CashPlanBill, CashPlanCategoryAmount, CashPlanMonth, CashPlanSheetLine } from '@/types'

type Money = (v: string | number | null | undefined) => string

/** A month of the cash plan read as a cash sheet (ADR 0080): what it starts
 *  from, what is still to come in and go out line by line, what is left at
 *  the end, and below it what already happened. Nothing here is typed in:
 *  the lines come from the budget, the card bills and the transactions. */
export function CashPlanSheet({
  month,
  plan,
  money,
  dayOf,
}: {
  month: CashPlanMonth
  plan: CashPlan
  money: Money
  dayOf: (iso: string) => string
}) {
  const { t } = useTranslation()
  const sheet = month.sheet ?? []
  // A line shows while something is still due, and a category with no
  // budget that already moved money shows as planned zero.
  const shown = (l: CashPlanSheetLine) => Number(l.due) > 0 || l.kind === 'unplanned'
  const dueIn = sheet.filter((l) => l.direction === 'inflow' && shown(l))
  const dueOut = sheet.filter((l) => l.direction === 'outflow' && shown(l))
  return (
    <div className="space-y-3 text-xs" data-testid="cash-plan-sheet">
      <p className="flex justify-between rounded-lg border border-border bg-card px-3 py-2 text-sm">
        <span>{month.partial ? t('cashPlan.startNow') : t('cashPlan.startFrom')}</span>
        <span className={cn('font-semibold tabular-nums', Number(month.start ?? 0) < 0 && 'text-rose-600 dark:text-rose-400')}>
          {money(month.start ?? '0')}
        </span>
      </p>

      <Section title={t('cashPlan.dueInTitle')} doneLabel={t('cashPlan.colDoneIn')} lines={dueIn} money={money} dayOf={dayOf} plan={plan} />
      <Section title={t('cashPlan.dueOutTitle')} doneLabel={t('cashPlan.colDoneOut')} lines={dueOut} money={money} dayOf={dayOf} plan={plan} typicalLines={month.typical_lines} />

      <p
        className="flex items-center justify-between rounded-lg border-2 border-border bg-card px-3 py-2 text-sm"
        data-testid="cash-plan-left"
      >
        <span>
          <span className="font-semibold">{t('cashPlan.left')}</span>
          <span className="block text-[11px] text-muted-foreground">{t('cashPlan.leftHow')}</span>
        </span>
        <span className={cn('text-base font-semibold tabular-nums', Number(month.balance) < 0 && 'text-rose-600 dark:text-rose-400')}>
          {money(month.balance)}
        </span>
      </p>

      <DoneList month={month} money={money} dayOf={dayOf} />
    </div>
  )
}

/** What already came into and went out of the accounts this month. */
/** What already came and went this month. `md` is the day view's own card;
 *  the default sits small inside a month's sheet. */
export function DoneList({
  month,
  money,
  dayOf,
  size = 'sm',
}: {
  month: CashPlanMonth
  money: Money
  dayOf: (iso: string) => string
  size?: 'sm' | 'md'
}) {
  const { t } = useTranslation()
  if ((month.done_lines ?? []).length === 0) return null
  const md = size === 'md'
  return (
    <div data-testid="cash-plan-done" className={cn(md && 'text-sm')}>
      <p className={cn('font-medium', md ? 'text-foreground' : 'text-muted-foreground')}>{t('cashPlan.soFar')}</p>
      <ul className={cn('mt-1', md ? 'mt-2 divide-y divide-dashed divide-border' : 'space-y-0.5 ps-3 text-muted-foreground')}>
        {(month.done_lines ?? []).map((line) => (
          <li key={`${line.direction}-${line.kind}-${line.name}`} className={cn(md && 'py-1.5')}>
            <p className="flex justify-between gap-4">
              <span>
                <span className="me-1 text-emerald-700 dark:text-emerald-400" aria-hidden>
                  ✓
                </span>
                {line.kind === 'bill' ? t('cashPlan.billPaid', { card: line.name ?? '' }) : (line.name ?? t('cashPlan.uncategorized'))}
              </span>
              <span className={cn('tabular-nums', line.direction === 'inflow' && 'text-emerald-700 dark:text-emerald-400')}>
                {line.direction === 'inflow' ? '+' : '−'}
                {money(line.amount)}
              </span>
            </p>
            <div className={cn('ps-4', md ? 'mt-0.5 text-xs text-muted-foreground' : 'text-[11px]')}>
              <CategoryLines lines={line.lines} money={money} />
              {(line.items ?? []).length > 0 && (
                <ul className="ps-3" data-testid="cash-plan-done-items">
                  {(line.items ?? []).map((item, n) => (
                    <li key={`${item.date}-${item.name}-${item.amount}-${n}`} className="flex justify-between gap-3">
                      <span>{t('cashPlan.datedItem', { name: item.name, date: dayOf(item.date) })}</span>
                      <span className="tabular-nums">{money(item.amount)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </li>
        ))}
      </ul>
      <p className={cn('text-muted-foreground', md ? 'mt-2 text-xs' : 'mt-1 text-[11px]')}>{t('cashPlan.soFarHint')}</p>
    </div>
  )
}

function Section({
  title,
  doneLabel,
  lines,
  money,
  dayOf,
  plan,
  typicalLines,
}: {
  title: string
  doneLabel: string
  lines: CashPlanSheetLine[]
  money: Money
  dayOf: (iso: string) => string
  plan: CashPlan
  typicalLines?: CashPlanCategoryAmount[]
}) {
  const { t } = useTranslation()
  // What people owe you comes as one block with a line per person (ADR 0176).
  const people = lines.filter((l) => l.kind === 'person')
  const rest = lines.filter((l) => l.kind !== 'person')
  return (
    <div>
      <div className="grid grid-cols-[1fr_6.5rem_6.5rem_6.5rem] gap-2 pb-1 text-[11px] uppercase tracking-wide text-muted-foreground">
        <span>{title}</span>
        <span className="text-end">{t('cashPlan.colPlanned')}</span>
        <span className="text-end">{doneLabel}</span>
        <span className="text-end">{t('cashPlan.colDue')}</span>
      </div>
      {lines.length === 0 ? (
        <p className="ps-3 text-muted-foreground">{t('cashPlan.nothingDue')}</p>
      ) : (
        <ul className="divide-y divide-dashed divide-border">
          {rest.map((line) => (
            <li key={line.key} className="grid grid-cols-[1fr_6.5rem_6.5rem_6.5rem] items-start gap-2 py-1.5">
              <LineName line={line} money={money} dayOf={dayOf} plan={plan} typicalLines={typicalLines} />
              <span className="text-end tabular-nums">{line.planned != null ? money(line.planned) : ''}</span>
              <span className="text-end tabular-nums text-muted-foreground">{line.kind === 'budget' || line.kind === 'unplanned' ? money(line.done) : ''}</span>
              <span className={cn('text-end font-semibold tabular-nums', line.direction === 'inflow' && 'text-emerald-700 dark:text-emerald-400')}>
                {money(line.due)}
              </span>
            </li>
          ))}
          {people.length > 0 && (
            <li className="py-1.5" data-testid="cash-plan-people">
              <p className="grid grid-cols-[1fr_6.5rem_6.5rem_6.5rem] items-start gap-2 font-medium">
                <span>{t('cashPlan.fromPeopleTitle')}</span>
                <span />
                <span />
                <span className="text-end font-semibold tabular-nums text-emerald-700 dark:text-emerald-400">
                  {money(people.reduce((sum, l) => sum + Number(l.due), 0))}
                </span>
              </p>
              <ul className="mt-0.5 space-y-0.5 ps-3 text-[11px] text-muted-foreground">
                {people.map((line) => (
                  <li key={line.key} className="grid grid-cols-[1fr_6.5rem_6.5rem_6.5rem] gap-2" data-testid="cash-plan-person">
                    <span>
                      {line.name}
                      {(line.dated ?? []).map((d) => ` · ${dayOf(d.date)}`).join('')}
                    </span>
                    <span />
                    <span />
                    <span className="text-end tabular-nums">{money(line.due)}</span>
                  </li>
                ))}
              </ul>
            </li>
          )}
        </ul>
      )}
    </div>
  )
}

function LineName({
  line,
  money,
  dayOf,
  plan,
  typicalLines,
}: {
  line: CashPlanSheetLine
  money: Money
  dayOf: (iso: string) => string
  plan: CashPlan
  typicalLines?: CashPlanCategoryAmount[]
}) {
  const { t } = useTranslation()
  const dated = line.dated ?? []
  const name =
    line.kind === 'bill' && line.bill
      ? t('cashPlan.billOf', { card: line.bill.account_name, date: dayOf(line.bill.due_date) })
      : line.kind === 'outside'
        ? line.direction === 'inflow'
          ? t('cashPlan.outsideIn')
          : t('cashPlan.outsideOut')
        : (line.name ?? t('cashPlan.uncategorized'))
  const tag = { budget: t('cashPlan.tagBudget'), bill: t('cashPlan.tagBill'), dated: t('cashPlan.tagDated'), person: t('cashPlan.tagDated'), outside: t('cashPlan.tagAverage'), unplanned: t('cashPlan.tagUnplanned') }[line.kind]
  return (
    <div>
      <p className="font-medium">
        {name}
        <span className="ms-1.5 rounded bg-muted px-1.5 py-px text-[10px] font-normal text-muted-foreground">{tag}</span>
      </p>
      {dated.length > 0 && (
        <ul className="mt-0.5 space-y-0.5 ps-3 text-[11px] text-muted-foreground" data-testid="cash-plan-dated">
          {dated.map((d) => (
            <li key={`${d.date}-${d.name}`} className="flex justify-between gap-3">
              <span>{t('cashPlan.datedItem', { name: d.name, date: dayOf(d.date) })}</span>
              <span className="tabular-nums">{money(d.amount)}</span>
            </li>
          ))}
        </ul>
      )}
      {line.kind === 'budget' && Number(line.card_planned ?? 0) > 0 && <BudgetSplit line={line} money={money} />}
      {line.kind === 'bill' && line.bill && <BillParts bill={line.bill} money={money} />}
      {line.kind === 'outside' && line.direction === 'outflow' && (
        <>
          <div className="text-[11px] text-muted-foreground" data-testid="cash-plan-typical-lines">
            <CategoryLines lines={typicalLines} money={money} />
          </div>
          <p className="text-[11px] text-muted-foreground">{t('cashPlan.typicalHow')}</p>
          {(plan.one_off_categories ?? []).length > 0 && (
            <p className="text-[11px] text-muted-foreground" data-testid="cash-plan-one-offs">
              {t('cashPlan.oneOffs', {
                names: plan.one_off_lines?.length
                  ? plan.one_off_lines.map((l) => `${l.category_name ?? t('cashPlan.uncategorized')} (${money(l.amount)})`).join(', ')
                  : plan.one_off_categories?.join(', '),
              })}
            </p>
          )}
        </>
      )}
    </div>
  )
}

/** A budget split between the accounts and the cards (ADR 0080): the
 * accounts' part is what the line's columns count, the card's reaches the
 * accounts with the bills. */
function BudgetSplit({ line, money }: { line: CashPlanSheetLine; money: Money }) {
  const { t } = useTranslation()
  const card = Number(line.card_planned ?? 0)
  const accounts = Math.max(Number(line.planned ?? 0) - card, 0)
  return (
    <ul className="mt-0.5 space-y-0.5 ps-3 text-[11px] text-muted-foreground" data-testid="cash-plan-split">
      <li>{t('cashPlan.splitAccounts', { planned: money(accounts), done: money(line.done), due: money(line.due) })}</li>
      <li>
        {t('cashPlan.splitCard', {
          planned: money(card),
          done: money(line.card_done ?? '0'),
          due: money(line.card_due ?? '0'),
        })}
      </li>
    </ul>
  )
}

/** What a card bill is made of. */
export function BillParts({ bill, money }: { bill: CashPlanBill; money: Money }) {
  const { t } = useTranslation()
  const parts: [string, string, CashPlanCategoryAmount[]?][] = [
    [t('cashPlan.billPosted'), String(Number(bill.posted) - Number(bill.posted_installments ?? 0)), bill.posted_lines],
    [t('cashPlan.billPostedInstallments'), bill.posted_installments ?? '0', bill.posted_installment_lines],
    [t('cashPlan.billInstallments'), bill.installments],
    [t('cashPlan.billSubscriptions'), bill.subscriptions],
    [t('cashPlan.billTypical'), bill.typical, bill.typical_lines],
    [t('cashPlan.billBudgeted'), bill.budgeted ?? '0', bill.budgeted_lines],
  ]
  return (
    <ul className="mt-0.5 space-y-0.5 text-[11px] text-muted-foreground" data-testid="cash-plan-bill">
      {parts
        .filter(([, value]) => Number(value) !== 0)
        .map(([label, value, lines]) => (
          <li key={label}>
            <p className="flex justify-between gap-3">
              <span>{label}</span>
              <span className="tabular-nums">{money(value)}</span>
            </p>
            <CategoryLines lines={lines} money={money} />
          </li>
        ))}
    </ul>
  )
}

/** What an estimated figure is made of, category by category. */
function CategoryLines({ lines, money }: { lines?: CashPlanCategoryAmount[]; money: Money }) {
  const { t } = useTranslation()
  if (!lines?.length) return null
  return (
    <ul className="ps-3">
      {lines.map((line) => (
        <li key={line.category_id ?? 'none'} className="flex justify-between gap-3">
          <span>{line.category_name ?? t('cashPlan.uncategorized')}</span>
          <span className="tabular-nums">{money(line.amount)}</span>
        </li>
      ))}
    </ul>
  )
}
