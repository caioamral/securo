import { beforeAll, describe, expect, it } from 'vitest'

import i18next, { type TFunction } from 'i18next'

import { describeNotification, notificationTarget } from '@/lib/notification-text'
import en from '@/locales/en.json'
import ptBR from '@/locales/pt-BR.json'
import type { AppNotification } from '@/types'

it('tells an account closing with its day and sends it to the backups', () => {
  const item = {
    id: 'n',
    notified_at: '2026-11-29T10:00:00Z',
    read_at: null,
    resolved_at: null,
    kind: 'account_closing',
    data: { closing_on: '2026-12-31' },
  } as AppNotification
  const t = ((key: string, values?: Record<string, string>) => `${key}${values?.date ? ` ${values.date}` : ''}`) as TFunction
  const text = describeNotification(item, { t, date: (iso) => `day ${iso}`, money: (a) => a })
  expect(text).toEqual({ title: 'accountClosing.title day 2026-12-31', detail: 'accountClosing.detail' })
  expect(notificationTarget(item)).toBe('/backups')
})

it('sends a kind this bundle does not know to the page with all of them', () => {
  expect(notificationTarget({ kind: 'from_a_newer_server', data: {} } as unknown as AppNotification)).toBe('/notifications')
})

it("tells a routine's report in the agent's words and opens it in the agent's routines", () => {
  const item = {
    id: 'n',
    notified_at: '2026-12-04T10:00:00Z',
    read_at: null,
    resolved_at: null,
    kind: 'agent_routine',
    data: { routine_id: 'r1', run_id: 'run1', agent_id: 'a1', routine: 'Cheaper subscriptions', title: 'Found a cheaper plan' },
  } as AppNotification
  const t = ((key: string, values?: Record<string, string>) => `${key}${values?.name ? ` ${values.name}` : ''}`) as TFunction
  const text = describeNotification(item, { t, date: (iso) => iso, money: (a) => a })
  expect(text).toEqual({ title: 'Found a cheaper plan', detail: 'notifications.routine.detail Cheaper subscriptions' })
  expect(notificationTarget(item)).toBe('/agents/a1?tab=routines&run=run1')
})

describe('detected recurring records (ADR 0077)', () => {
  const bundles = i18next.createInstance()

  beforeAll(async () => {
    await bundles.init({
      lng: 'en',
      resources: { en: { translation: en }, 'pt-BR': { translation: ptBR } },
      interpolation: { escapeValue: false },
    })
  })

  function detected(count: number, assistant: boolean): AppNotification {
    return {
      id: 'n',
      notified_at: '2026-12-07T10:00:00Z',
      read_at: null,
      resolved_at: null,
      kind: 'recurring_detected',
      data: { count, recurring_ids: Array.from({ length: count }, (_, i) => `r${i}`), trigger: 'first_sync', assistant },
    }
  }

  function sentence(lng: string, count: number, assistant: boolean): string {
    const t = bundles.getFixedT(lng) as unknown as TFunction
    const { title, detail } = describeNotification(detected(count, assistant), { t, date: (iso) => iso, money: (a) => a })
    return `${title} ${detail}`
  }

  it.each([
    ['en', 3, true, "Your assistant found patterns in your transactions and created 3 recurring items. If any of them isn't really recurring, you can delete it."],
    ['en', 1, true, "Your assistant found patterns in your transactions and created 1 recurring item. If any of them isn't really recurring, you can delete it."],
    ['en', 3, false, "We found patterns in your transactions and created 3 recurring items. If any of them isn't really recurring, you can delete it."],
    ['en', 1, false, "We found patterns in your transactions and created 1 recurring item. If any of them isn't really recurring, you can delete it."],
    ['pt-BR', 3, true, 'Seu assistente encontrou padrões nas suas transações e criou 3 recorrências. Se alguma delas não for recorrente de verdade, é só excluir.'],
    ['pt-BR', 1, true, 'Seu assistente encontrou padrões nas suas transações e criou 1 recorrência. Se alguma delas não for recorrente de verdade, é só excluir.'],
    ['pt-BR', 3, false, 'Encontramos padrões nas suas transações e criamos 3 recorrências. Se alguma delas não for recorrente de verdade, é só excluir.'],
  ])('says it in %s for %i records (assistant: %s)', (lng, count, assistant, expected) => {
    expect(sentence(lng, count, assistant)).toBe(expected)
  })

  it('opens the recurring page on the detected records', () => {
    expect(notificationTarget(detected(2, true))).toBe('/recurring?source=detected')
  })
})

describe('notices of ADR 0111', () => {
  const bundles = i18next.createInstance()
  const base = { id: 'n', notified_at: '2026-12-12T10:00:00Z', read_at: null, resolved_at: null }
  const context = (lng: string) => ({
    t: bundles.getFixedT(lng),
    date: (iso: string) => `day ${iso}`,
    money: (amount: string, currency: string) => `${currency} ${amount}`,
    month: (iso: string) => `month ${iso.slice(0, 7)}`,
  })

  beforeAll(async () => {
    await bundles.init({ lng: 'en', resources: { en: { translation: en }, 'pt-BR': { translation: ptBR } } })
  })

  it('tells a recurring bill and a card bill coming due, each where it is paid', () => {
    const bill = {
      ...base,
      kind: 'bill_due',
      data: { source: 'recurring', recurring_id: 'r1', name: 'Aluguel', date: '2026-12-15', amount: '2500.00', currency: 'BRL' },
    } as AppNotification
    expect(describeNotification(bill, context('pt-BR'))).toEqual({
      title: 'Aluguel vence em day 2026-12-15',
      detail: 'BRL 2500.00 a pagar.',
    })
    expect(notificationTarget(bill)).toBe('/recurring')
    const card = {
      ...base,
      kind: 'bill_due',
      data: { source: 'card', account_id: 'a1', name: 'Nubank', date: '2026-12-14', amount: '1800.00', currency: 'BRL' },
    } as AppNotification
    expect(describeNotification(card, context('en')).title).toBe('Nubank bill is due on day 2026-12-14')
    expect(notificationTarget(card)).toBe('/accounts/a1')
  })

  it('tells a large expense with its amount', () => {
    const item = {
      ...base,
      kind: 'large_transaction',
      data: { transaction_id: 't1', name: 'Loja', date: '2026-12-11', amount: '3200.00', currency: 'BRL' },
    } as AppNotification
    expect(describeNotification(item, context('pt-BR')).title).toBe('Gasto alto: BRL 3200.00 em Loja')
    expect(notificationTarget(item)).toBe('/transactions')
  })

  it('opens the month to close and the month without a budget', () => {
    const close = { ...base, kind: 'month_close_pending', data: { month: '2026-11-01' } } as AppNotification
    expect(describeNotification(close, context('pt-BR')).title).toBe('Hora de fechar month 2026-11')
    expect(notificationTarget(close)).toBe('/budgets/close/2026-11')
    const missing = { ...base, kind: 'budget_missing', data: { month: '2027-01-01' } } as AppNotification
    expect(describeNotification(missing, context('en')).title).toBe('Month 2027-01 has no budget yet')
    expect(notificationTarget(missing)).toBe('/budgets?month=2027-01')
  })

  it('tells a figure that moved a lot and opens the screen it is on', () => {
    const item = {
      ...base,
      kind: 'number_varied',
      data: { screen: 'get_installments', count: 1, figures: [{ name: 'remaining_total', before: '100', after: '150', percent: '50' }] },
    } as AppNotification
    expect(describeNotification(item, context('en')).title).toContain('+50')
    expect(notificationTarget(item)).toBe('/dividas?tab=installments')
    const habits = { ...item, data: { ...item.data, screen: 'get_card_recurring' } } as AppNotification
    expect(notificationTarget(habits)).toBe('/recurring')
  })
})
