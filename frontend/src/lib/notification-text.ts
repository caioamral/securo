import type { TFunction } from 'i18next'
import { ArchiveX, BellRing, CalendarCheck, CalendarClock, CalendarPlus, CalendarX, CalendarX2, Flag, Gauge, HandCoins, History, Link2, PiggyBank, ReceiptText, Repeat, Sparkles, TrendingUp, Unplug, Users, type LucideIcon } from 'lucide-react'
import { forwardArrow } from '@/lib/format'
import type { AppNotification, AppNotificationKind, QuotaCounterExcess } from '@/types'

export const NOTIFICATION_ICONS: Record<AppNotificationKind, LucideIcon> = {
  connection_error: Unplug,
  recurring_failed: CalendarX2,
  budget_threshold: PiggyBank,
  flag_overdue: Flag,
  reconciliation_pending: Link2,
  category_suggestions: Sparkles,
  invoice_overdue: ReceiptText,
  group_expense: Users,
  group_settlement: HandCoins,
  backup_failed: ArchiveX,
  quota_excess: Gauge,
  account_closing: CalendarX,
  agent_routine: CalendarClock,
  recurring_detected: Repeat,
  bill_due: BellRing,
  large_transaction: TrendingUp,
  month_close_pending: CalendarCheck,
  budget_missing: CalendarPlus,
  number_varied: History,
}

/** One line per limit the account is above: where it stands and how many to remove to fit. */
export function quotaExcessLines(
  t: TFunction,
  counters: Array<Pick<QuotaCounterExcess, 'current' | 'maximum' | 'excess'> & { counter: string }>,
): string[] {
  return counters
    .filter((c) => c.excess > 0)
    .map((c) => t(`quota.counter.${c.counter}`, { current: c.current, maximum: c.maximum ?? 0, excess: c.excess }))
}

function capitalize(text: string): string {
  return text.charAt(0).toLocaleUpperCase() + text.slice(1)
}

/** Whether this bundle has the words and the icon of a kind. */
export function isKnownKind(kind: string): kind is AppNotificationKind {
  return Object.hasOwn(NOTIFICATION_ICONS, kind)
}

export interface NotificationTextContext {
  t: TFunction
  date: (iso: string) => string
  money: (amount: string, currency: string) => string
  /** A month, from its first day; the plain year and month when not given. */
  month?: (iso: string) => string
}

/** The sentence is written here, from ids and numbers, never by the server. */
export function describeNotification(
  item: AppNotification,
  { t, date, money, month = (iso) => iso.slice(0, 7) }: NotificationTextContext,
): { title: string; detail: string } {
  switch (item.kind) {
    case 'connection_error':
      return {
        title: t('notifications.connection.title', { name: item.data.name }),
        detail:
          item.data.code === 'rate_limited'
            ? t('notifications.connection.rateLimited')
            : t(`accounts.syncFailure.${item.data.code}`),
      }
    case 'recurring_failed':
      return {
        title: t('notifications.recurring.title', { name: item.data.name }),
        detail: t('notifications.recurring.detail', { date: date(item.data.date) }),
      }
    case 'budget_threshold': {
      const percent = Math.floor((Number(item.data.actual) / Number(item.data.budget)) * 100)
      return {
        title:
          item.data.threshold >= 100
            ? t('notifications.budget.reached', { name: item.data.name })
            : t('notifications.budget.close', { name: item.data.name, percent }),
        detail: t('notifications.budget.detail', {
          actual: money(item.data.actual, item.data.currency),
          budget: money(item.data.budget, item.data.currency),
        }),
      }
    }
    case 'flag_overdue':
      return {
        title: t('notifications.flag.title', { number: item.data.count }),
        detail: t('notifications.flag.detail'),
      }
    case 'reconciliation_pending':
      return {
        title: t('notifications.match.title', { number: item.data.count }),
        detail: t('notifications.match.detail'),
      }
    case 'category_suggestions':
      return {
        title: t('notifications.categorySuggestion.title', { number: item.data.count }),
        detail: t('notifications.categorySuggestion.detail'),
      }
    case 'invoice_overdue':
      return {
        title: t('notifications.invoice.title', { name: item.data.name }),
        detail: t('notifications.invoice.detail', {
          amount: money(item.data.amount, item.data.currency),
          date: date(item.data.date),
        }),
      }
    case 'group_expense': {
      const { data } = item
      if ('count' in data) {
        return {
          title: t('notifications.group.batch', { actor: data.actor, number: data.count }),
          detail: data.group,
        }
      }
      return {
        title: t(data.changed ? 'notifications.group.changed' : 'notifications.group.added', {
          actor: data.actor,
          name: data.name,
        }),
        detail: t('notifications.group.share', { group: data.group, amount: money(data.share, data.currency) }),
      }
    }
    case 'group_settlement': {
      const { actor, payer, receiver, amount, currency, group } = item.data
      return {
        title: t('notifications.group.paid', { actor }),
        detail: `${payer} ${forwardArrow()} ${receiver}: ${money(amount, currency)} · ${group}`,
      }
    }
    case 'backup_failed':
      return {
        title: t('notifications.backup.title'),
        detail: t('notifications.backup.detail', { date: date(item.data.failed_at) }),
      }
    case 'quota_excess': {
      const { data } = item
      const lines = quotaExcessLines(t, data.counters).join(' · ')
      return {
        title: data.in_effect
          ? t('quota.aboveTitle')
          : t('quota.aboveTitleFrom', { date: date(data.effective_at) }),
        detail: data.sync_paused ? `${t('quota.syncPaused')} ${lines}` : lines,
      }
    }
    case 'account_closing':
      return {
        title: t('accountClosing.title', { date: date(item.data.closing_on) }),
        detail: t('accountClosing.detail'),
      }
    case 'agent_routine':
      // The title is the agent's own words, in the person's language (ADR 0070).
      return { title: item.data.title, detail: t('notifications.routine.detail', { name: item.data.routine }) }
    case 'recurring_detected':
      // The assistant found them when agents are on; otherwise Securo did (ADR 0077).
      return {
        title: t(item.data.assistant ? 'notifications.detected.assistant' : 'notifications.detected.neutral', {
          count: item.data.count,
        }),
        detail: t('notifications.detected.detail'),
      }
    case 'bill_due': {
      const { data } = item
      const values = { name: data.name, date: date(data.date), amount: money(data.amount, data.currency) }
      return data.source === 'card'
        ? { title: t('notifications.billDue.cardTitle', values), detail: t('notifications.billDue.cardDetail', values) }
        : { title: t('notifications.billDue.title', values), detail: t('notifications.billDue.detail', values) }
    }
    case 'large_transaction':
      return {
        title: t('notifications.largeTransaction.title', {
          name: item.data.name,
          amount: money(item.data.amount, item.data.currency),
        }),
        detail: t('notifications.largeTransaction.detail', { date: date(item.data.date) }),
      }
    case 'month_close_pending':
      return {
        title: t('notifications.monthClose.title', { month: month(item.data.month) }),
        detail: t('notifications.monthClose.detail'),
      }
    case 'budget_missing':
      return {
        // The month opens the sentence in several languages, and is written in lowercase in some.
        title: capitalize(t('notifications.budgetMissing.title', { month: month(item.data.month) })),
        detail: t('notifications.budgetMissing.detail'),
      }
    case 'number_varied': {
      const first = item.data.figures[0]
      const percent = Number(first?.percent ?? 0)
      return {
        title: t('notifications.numberVaried.title', {
          screen: t(`numberHistory.screens.${item.data.screen}`, { defaultValue: '' }),
          figure: t(`numberHistory.figures.${first?.name}`, { defaultValue: first?.name ?? '' }),
          percent: `${percent > 0 ? '+' : ''}${percent}`,
        }),
        detail: t('notifications.numberVaried.detail', { count: item.data.count }),
      }
    }
    // A kind newer than this bundle: said without its words, so the rest still shows.
    default:
      return { title: t('notifications.title'), detail: '' }
  }
}

/** Where it gets fixed. */
/** Where each screen with a history of its figures lives (ADR 0204). */
const NUMBER_SCREENS: Record<string, string> = {
  get_card_recurring: '/recurring',
  get_installments: '/dividas?tab=installments',
  get_card_bills: '/dividas?tab=bills',
  get_debt_overview: '/dividas',
  get_cash_plan: '/reports?tab=cash_plan',
  get_budget_report: '/reports?tab=budget_report',
  get_income_consumption: '/reports?tab=income_expenses',
  get_category_statement: '/reports?tab=statement',
  get_money_map: '/reports?tab=money_map',
  budget_comparison: '/budgets',
}

export function notificationTarget(item: AppNotification): string {
  switch (item.kind) {
    case 'connection_error':
      return item.data.plugin_id ? `/plugins/${item.data.plugin_id}` : '/accounts'
    case 'recurring_failed':
      return '/recurring'
    case 'budget_threshold':
      return '/budgets'
    case 'flag_overdue':
      return '/transactions?flagged=overdue'
    case 'reconciliation_pending':
    case 'category_suggestions':
      return '/rules?tab=queue'
    case 'invoice_overdue':
      return `/invoices/${item.data.invoice_id}`
    case 'group_expense':
    case 'group_settlement':
      return `/groups/${item.data.group_id}`
    case 'backup_failed':
      return '/backups'
    case 'quota_excess':
      // Connections are removed from the accounts page; the other limits from the workspace menu.
      return item.data.counters.some((c) => c.counter === 'max_bank_connections' && c.excess > 0)
        ? '/accounts'
        : '/notifications'
    case 'account_closing':
      // Taking a backup to keep is what is left to do before the day.
      return '/backups'
    case 'agent_routine':
      return `/agents/${item.data.agent_id}?tab=routines&run=${item.data.run_id}`
    case 'recurring_detected':
      return '/recurring?source=detected'
    case 'bill_due':
      return item.data.source === 'card' ? `/accounts/${item.data.account_id}` : '/recurring'
    case 'large_transaction':
      return '/transactions'
    case 'month_close_pending':
      return `/budgets/close/${item.data.month.slice(0, 7)}`
    case 'budget_missing':
      return `/budgets?month=${item.data.month.slice(0, 7)}`
    case 'number_varied':
      return NUMBER_SCREENS[item.data.screen] ?? '/recurring'
    // A kind newer than this bundle.
    default:
      return '/notifications'
  }
}
