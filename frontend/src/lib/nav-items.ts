import {
  ArrowLeftRight,
  BarChart3,
  Building2,
  Scale,
  HandCoins,
  Landmark,
  PiggyBank,
  Receipt,
  Repeat,
  SlidersHorizontal,
  Tag,
  Target,
  Upload,
  Users,
} from 'lucide-react'
// Relative, not aliased: this file is pulled into the test project,
// which compiles without the `@/*` path mapping (see tsconfig.node.json).
import type { ModuleId } from './modules'

/**
 * Sidebar destinations. Lives outside `app-layout.tsx` so the filtering
 * below can be tested without mounting the whole layout.
 *
 * Every link carries the module it belongs to. That is what makes the
 * "a personal workspace shows exactly what it always showed" guarantee
 * checkable rather than aspirational.
 */
export type NavItem =
  | {
      type: 'link'
      key: string
      path: string
      icon: React.ElementType
      module: ModuleId
      // A second way into a module that already has its own link.
      shortcut?: true
      // Other paths that belong to this link's page (its tabs).
      alsoActiveOn?: string[]
    }
  | { type: 'separator'; labelKey: string }

export const navItems: NavItem[] = [
  // The dashboard ("Painel") is now reachable by clicking the Securo
  // logo + name in the sidebar header — no dedicated menu item to keep
  // the sidebar focused on the main destinations. Transactions sits
  // inside the ACCOUNTS section since it's account-scoped data.
  { type: 'separator', labelKey: 'nav.groupAccounts' },
  { type: 'link', key: 'transactions', path: '/transactions', icon: ArrowLeftRight, module: 'transactions' },
  { type: 'link', key: 'invoices', path: '/invoices', icon: Receipt, module: 'invoices' },
  { type: 'link', key: 'accounts', path: '/accounts', icon: Building2, module: 'accounts' },
  { type: 'link', key: 'debts', path: '/dividas', icon: Scale, module: 'accounts', shortcut: true },
  { type: 'link', key: 'import', path: '/import', icon: Upload, module: 'import' },
  { type: 'separator', labelKey: 'nav.groupAnalysis' },
  { type: 'link', key: 'reports', path: '/reports', icon: BarChart3, module: 'reports' },
  { type: 'link', key: 'assets', path: '/assets', icon: Landmark, module: 'assets' },
  { type: 'link', key: 'recurring', path: '/recurring', icon: Repeat, module: 'recurring' },
  // Splits with single people and with groups are one page, two tabs.
  { type: 'link', key: 'people', path: '/people', icon: HandCoins, module: 'split_groups', alsoActiveOn: ['/groups'] },
  { type: 'separator', labelKey: 'nav.groupPlanning' },
  { type: 'link', key: 'budgets', path: '/budgets', icon: PiggyBank, module: 'budgets' },
  { type: 'link', key: 'goals', path: '/goals', icon: Target, module: 'goals' },
  { type: 'separator', labelKey: 'nav.groupSetup' },
  { type: 'link', key: 'categories', path: '/categories', icon: Tag, module: 'categories' },
  { type: 'link', key: 'payees', path: '/payees', icon: Users, module: 'payees' },
  { type: 'link', key: 'rules', path: '/rules', icon: SlidersHorizontal, module: 'rules' },
]

/**
 * Drop links whose module is off, then drop any section header left
 * with nothing under it. Without the second pass, hiding a section's
 * only link leaves a floating heading.
 */
export function visibleNavItems(
  items: NavItem[],
  hasModule: (id: ModuleId) => boolean,
): NavItem[] {
  const kept = items.filter((item) => item.type !== 'link' || hasModule(item.module))
  return kept.filter((item, index) => {
    if (item.type !== 'separator') return true
    // Links always follow their own header, so the item right after a
    // header is either one of its links or the next header.
    const next = kept[index + 1]
    return next !== undefined && next.type === 'link'
  })
}

/**
 * The links in the order someone dragged them into, each inside its own
 * section: sections keep Securo's order, and a link never leaves its section.
 * `order` is a list of link keys. Keys it doesn't name (a link added in a
 * later version) keep their place after the ones it does; keys it names that
 * no longer exist are ignored.
 */
export function orderNavItems(items: NavItem[], order: readonly string[] | null | undefined): NavItem[] {
  if (!order || order.length === 0) return items
  const rank = new Map(order.map((key, index) => [key, index]))
  const result: NavItem[] = []
  let section: Extract<NavItem, { type: 'link' }>[] = []
  const flush = () => {
    const ranked = section.map((link, index) => ({ link, index, at: rank.get(link.key) ?? Infinity }))
    ranked.sort((a, b) => a.at - b.at || a.index - b.index)
    result.push(...ranked.map(({ link }) => link))
    section = []
  }
  for (const item of items) {
    if (item.type === 'separator') {
      flush()
      result.push(item)
    } else {
      section.push(item)
    }
  }
  flush()
  return result
}

/**
 * The key order to save after dragging link `from` onto link `to`, or null
 * when the move doesn't stand (the same link, an unknown one, or another
 * section). `items` is the full, ordered list, hidden links included, so
 * their places are kept.
 */
export function moveNavLink(items: NavItem[], from: string, to: string): string[] | null {
  if (from === to) return null
  const sectionOf = new Map<string, number>()
  let section = 0
  for (const item of items) {
    if (item.type === 'separator') section += 1
    else sectionOf.set(item.key, section)
  }
  if (!sectionOf.has(from) || sectionOf.get(from) !== sectionOf.get(to)) return null
  const keys = items.flatMap((item) => (item.type === 'link' ? [item.key] : []))
  const fromIndex = keys.indexOf(from)
  const toIndex = keys.indexOf(to)
  keys.splice(fromIndex, 1)
  keys.splice(toIndex, 0, from)
  return keys
}

/** A saved order as read from the account's preferences: a list of keys, or nothing. */
export function savedNavOrder(preferences: unknown): string[] | null {
  if (typeof preferences !== 'object' || preferences === null) return null
  const value = (preferences as Record<string, unknown>).nav_order
  return Array.isArray(value) && value.every((key) => typeof key === 'string') ? value : null
}
