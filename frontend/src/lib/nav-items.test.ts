import { describe, it, expect } from 'vitest'
import { moveNavLink, navItems, orderNavItems, savedNavOrder, visibleNavItems, type NavItem } from './nav-items'
import { MODULE_IDS, type ModuleId } from './modules'

const all = () => true
const none = () => false
const allExcept =
  (...off: ModuleId[]) =>
  (id: ModuleId) =>
    !off.includes(id)

// Mirrors the backend's PersonalPolicy result. Spelled out rather than
// derived, so a change that takes a link away from existing users has
// to be a deliberate edit here.
const PERSONAL_MODULES: ModuleId[] = [
  'transactions',
  'accounts',
  'import',
  'reports',
  'assets',
  'budgets',
  'goals',
  'recurring',
  'categories',
  'payees',
  'split_groups',
  'rules',
]

const linkKeys = (items: NavItem[]) =>
  items.filter((i) => i.type === 'link').map((i) => i.key)

describe('nav catalog', () => {
  it('maps every link to a known module', () => {
    for (const item of navItems) {
      if (item.type !== 'link') continue
      expect(MODULE_IDS).toContain(item.module)
    }
  })

  it('has a link for every module in the catalog', () => {
    const covered = navItems.flatMap((i) => (i.type === 'link' && !i.shortcut ? [i.module] : []))
    expect([...covered].sort()).toEqual([...MODULE_IDS].sort())
  })

  it('gives every link a distinct module', () => {
    const covered = navItems.flatMap((i) => (i.type === 'link' && !i.shortcut ? [i.module] : []))
    expect(new Set(covered).size).toBe(covered.length)
  })
})

describe('visibleNavItems', () => {
  it('renders a personal workspace exactly as before modules existed', () => {
    const personal = visibleNavItems(navItems, (id) => PERSONAL_MODULES.includes(id))
    expect(linkKeys(personal)).toEqual([
      'transactions',
      'accounts',
      'people',
      'import',
      'reports',
      'assets',
      'recurring',
      'debts',
      'budgets',
      'goals',
      'categories',
      'payees',
      'rules',
    ])
    // All four section headers survive.
    expect(personal.filter((i) => i.type === 'separator').map((i) => i.labelKey)).toEqual([
      'nav.groupAccounts', 'nav.groupAnalysis', 'nav.groupPlanning', 'nav.groupSetup',
    ])
  })

  it('adds invoices for a workspace that has it', () => {
    const business = visibleNavItems(navItems, all)
    expect(linkKeys(business)).toContain('invoices')
    // And it does not disturb the rest of the order.
    expect(linkKeys(business).indexOf('invoices')).toBe(1)
  })

  it('hides a section header once its last link goes', () => {
    const items: NavItem[] = [
      { type: 'separator', labelKey: 'a' },
      { type: 'link', key: 'one', path: '/1', icon: () => null, module: 'reports' },
      { type: 'separator', labelKey: 'b' },
      { type: 'link', key: 'two', path: '/2', icon: () => null, module: 'assets' },
    ]
    const result = visibleNavItems(items, allExcept('reports'))
    expect(result.map((i) => (i.type === 'separator' ? i.labelKey : i.key))).toEqual([
      'b',
      'two',
    ])
  })

  it('keeps a section header while any of its links remain', () => {
    const result = visibleNavItems(navItems, allExcept('transactions', 'invoices'))
    const labels = result.filter((i) => i.type === 'separator').map((i) => i.labelKey)
    expect(labels).toContain('nav.groupAccounts')
    expect(linkKeys(result)).toContain('accounts')
  })

  it('drops every header when no module is on', () => {
    expect(visibleNavItems(navItems, none)).toEqual([])
  })

  it('leaves a trailing header out rather than dangling', () => {
    const items: NavItem[] = [
      { type: 'link', key: 'one', path: '/1', icon: () => null, module: 'reports' },
      { type: 'separator', labelKey: 'trailing' },
      { type: 'link', key: 'two', path: '/2', icon: () => null, module: 'assets' },
    ]
    const result = visibleNavItems(items, allExcept('assets'))
    expect(result.map((i) => (i.type === 'separator' ? i.labelKey : i.key))).toEqual(['one'])
  })
})

describe('orderNavItems', () => {
  const sections = (items: NavItem[]) => items.filter((item) => item.type === 'separator').map((item) => item.labelKey)

  it('keeps the default without a saved order', () => {
    expect(orderNavItems(navItems, null)).toBe(navItems)
    expect(orderNavItems(navItems, [])).toBe(navItems)
  })

  it('reorders links inside their own section and keeps the sections in place', () => {
    const ordered = orderNavItems(navItems, ['rules', 'categories', 'goals', 'budgets'])
    expect(sections(ordered)).toEqual(sections(navItems))
    expect(linkKeys(ordered)).toEqual([
      'transactions', 'invoices', 'accounts', 'people', 'import',
      'reports', 'assets', 'recurring', 'debts',
      'goals', 'budgets',
      'rules', 'categories', 'payees',
    ])
  })

  it('never moves a link to another section, even when the order says so', () => {
    const ordered = orderNavItems(navItems, ['rules', 'transactions'])
    expect(linkKeys(ordered).slice(0, 4)).toEqual(['transactions', 'invoices', 'accounts', 'people'])
    expect(linkKeys(ordered).slice(-3)).toEqual(['rules', 'categories', 'payees'])
  })

  it('ignores unknown keys', () => {
    expect(linkKeys(orderNavItems(navItems, ['gone', 'import']))).toContain('import')
    expect(orderNavItems(navItems, ['gone', 'import']).length).toBe(navItems.length)
  })
})

describe('moveNavLink', () => {
  it('moves a link onto another in the same section', () => {
    const keys = moveNavLink(navItems, 'import', 'transactions')
    expect(keys?.slice(0, 5)).toEqual(['import', 'transactions', 'invoices', 'accounts', 'people'])
    expect(linkKeys(orderNavItems(navItems, keys))).toEqual(keys)
  })

  it('refuses a move across sections or onto itself', () => {
    expect(moveNavLink(navItems, 'rules', 'transactions')).toBeNull()
    expect(moveNavLink(navItems, 'rules', 'rules')).toBeNull()
    expect(moveNavLink(navItems, 'gone', 'rules')).toBeNull()
  })
})

describe('savedNavOrder', () => {
  it('reads a list of keys and nothing else', () => {
    expect(savedNavOrder({ nav_order: ['a', 'b'] })).toEqual(['a', 'b'])
    expect(savedNavOrder({ nav_order: 'a' })).toBeNull()
    expect(savedNavOrder({ nav_order: [1] })).toBeNull()
    expect(savedNavOrder(null)).toBeNull()
    expect(savedNavOrder({})).toBeNull()
  })
})
