import type { ProposalData } from '@/lib/agent-proposals'

/** Proposal kinds whose card applies by running the tool again with `apply=true`
 *  (POST /api/agents/proposals/apply), the way an external MCP client does.
 *  The backend keeps the same list in `APPLIED_BY_THE_TOOL`; a test compares them. */
export const REPLAY_KINDS = [
  'accept_category_suggestions',
  'add_person',
  'classify_assets',
  'clear_loan_payment_splits',
  'close_month',
  'create_loan_account',
  'delete_category',
  'enable_holding_trade_import',
  'fill_price_history',
  'import_b3_statement',
  'import_transactions',
  'link_asset_recurring',
  'link_asset_transactions',
  'link_recurring_transaction',
  'mark_asset_received',
  'merge_card_habits',
  'merge_card_subscriptions',
  'merge_categories',
  'move_to_next_bill',
  'receive_from_person',
  'remove_price_history',
  'set_allocation_targets',
  'set_holding_cost',
  'set_person_schedule',
  'settle_with_person',
  'split_loan_payments',
  'split_with_person',
  'unlink_asset_recurring',
  'unlink_asset_transactions',
  'unlink_recurring_transaction',
  'unmark_asset_received',
  'update_category',
  'update_category_group',
  'update_loan_account',
  'update_reconciliation_rule',
] as const

export type ReplayKind = (typeof REPLAY_KINDS)[number]

export function isReplayKind(kind: unknown): kind is ReplayKind {
  return (REPLAY_KINDS as readonly unknown[]).includes(kind)
}

/** The tool a kind's card sends back to be applied. */
export function replayTool(kind: ReplayKind): string {
  return `propose_${kind}`
}

type Obj = Record<string, unknown>

const obj = (v: unknown): Obj => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Obj) : {})
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])
const text = (v: unknown, fallback = '?'): string => (v == null || v === '' ? fallback : String(v))

/** The numbers and names a kind's one-line summary is built from. */
export function replaySummaryParams(kind: ReplayKind, d: ProposalData): Record<string, string | number> {
  const x = d as Obj
  switch (kind) {
    case 'accept_category_suggestions':
      return { count: Number(x.affected_count ?? list(x.affected).length) }
    case 'classify_assets':
      return { count: list(x.changes).length }
    case 'fill_price_history':
      return { asset: text(obj(x.asset).name), from: text(x.from), to: text(x.to) }
    case 'remove_price_history':
      return { asset: text(obj(x.asset).name), count: Number(x.count ?? 0) }
    case 'clear_loan_payment_splits':
      return { count: Number(x.clear_count ?? list(x.payments).length) }
    case 'close_month':
      return { month: text(x.month), count: list(x.budget_changes).length }
    case 'create_loan_account':
      return { name: text(obj(x.proposed).name) }
    case 'enable_holding_trade_import':
      return { count: list(x.connections).length }
    case 'import_b3_statement':
      return { count: Number(x.parsed_count ?? 0), file: text(x.filename, '') }
    case 'import_transactions':
      return {
        count: Number(x.parsed_count ?? 0),
        account: text(obj(x.account).name),
        file: text(x.filename, ''),
      }
    case 'link_asset_recurring':
      return { asset: text(obj(x.asset).name), count: list(x.recurring).length }
    case 'merge_categories':
      return { count: list(x.sources).length, target: text(obj(x.target).name) }
    case 'delete_category':
      return { name: text(obj(x.target).name) }
    case 'mark_asset_received':
    case 'unmark_asset_received':
      return { asset: text(obj(x.asset).name) }
    case 'unlink_asset_recurring':
      return { asset: text(obj(x.asset).name), bill: text(obj(x.recurring).description ?? obj(x.recurring).name) }
    case 'link_asset_transactions':
    case 'unlink_asset_transactions':
      return { asset: text(obj(x.asset).name), count: list(x.transactions).length }
    case 'link_recurring_transaction':
      return {
        bill: text(obj(x.recurring).description),
        transaction: text(obj(x.transaction).description),
      }
    case 'unlink_recurring_transaction':
      return { transaction: text(obj(x.transaction).description) }
    case 'move_to_next_bill':
      return { count: Number(x.purchases_moved ?? 0), date: text(x.to_bill_due_date) }
    case 'set_allocation_targets':
      return { count: list(x.after).length }
    case 'set_holding_cost':
      return { count: list(x.holdings).length }
    case 'add_person':
      return { name: text(obj(x.person).name) }
    case 'split_with_person':
    case 'receive_from_person':
      return { name: text(obj(x.person).name), count: Number(x.count ?? list(x.transactions).length) }
    case 'settle_with_person':
      return { name: text(obj(x.person).name), amount: text(obj(x.settlement).amount) }
    case 'merge_card_habits':
      return {
        habit: text(obj(x.habit).brand),
        into: x.into ? text(obj(x.into).brand) : '—',
      }
    case 'merge_card_subscriptions':
      return {
        subscription: text(obj(x.subscription).brand),
        into: x.into ? text(obj(x.into).brand) : '—',
      }
    case 'set_person_schedule':
      return {
        name: text(obj(x.person).name),
        changes: Object.keys(obj(x.changes)).join(', ') || '—',
      }
    case 'split_loan_payments':
      return { loan: text(obj(x.loan).name), count: list(x.payments).length }
    case 'update_category':
    case 'update_category_group':
    case 'update_loan_account':
      return { name: text(obj(x.target).name), changes: Object.keys(obj(x.changes)).join(', ') || '—' }
    case 'update_reconciliation_rule':
      return {
        name: text(obj(x.proposed).name ?? obj(x.current).name ?? obj(x.current).id),
        changes: Object.keys(obj(x.changes)).join(', ') || '—',
      }
  }
}

/** The rows a card lists under its summary: the first few things the tool will touch. */
export function replayItems(kind: ReplayKind, d: ProposalData): string[] {
  const x = d as Obj
  const label = (o: unknown): string => {
    const r = obj(o)
    const name = r.description ?? r.name ?? r.category_name ?? r.institution_name ?? r.asset_name ?? r.asset_class ?? r.id
    const money = typeof r.amount === 'number' ? ` · ${r.amount}` : ''
    return `${text(name)}${money}`
  }
  const rows = (v: unknown) => list(v).map(label)
  switch (kind) {
    case 'accept_category_suggestions':
      return rows(x.affected)
    case 'classify_assets':
      return rows(x.changes)
    case 'clear_loan_payment_splits':
    case 'split_loan_payments':
      return rows(x.payments)
    case 'split_with_person':
    case 'receive_from_person':
      return rows(x.transactions)
    case 'close_month':
      return rows(x.budget_changes)
    case 'enable_holding_trade_import':
      return rows(x.connections)
    case 'import_b3_statement':
    case 'import_transactions':
      return rows(x.sample)
    case 'link_asset_recurring':
      return rows(x.recurring)
    case 'link_asset_transactions':
    case 'unlink_asset_transactions':
      return rows(x.transactions)
    case 'merge_categories':
      return rows(x.sources)
    case 'set_allocation_targets':
      return rows(x.after)
    case 'set_holding_cost':
      return rows(x.holdings)
    default:
      return []
  }
}

/** What the tool answered once it ran: a refusal comes back as a normal answer. */
export function replayFailure(result: Obj): string | null {
  if (typeof result.error === 'string' && result.error) return result.error
  if (result.applied === false) return 'not applied'
  return null
}
