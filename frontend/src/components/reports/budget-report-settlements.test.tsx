import { describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { BudgetReportSettlements } from '@/components/reports/budget-report-settlements'
import { renderWithProviders, t } from '@/test/utils'
import type { PersonSettlement } from '@/types'

vi.mock('@/lib/api', () => ({}))

const money = (v: string | number | null | undefined) => `$${Number(v ?? 0).toFixed(2)}`
const shay = (months: PersonSettlement['months'], missing = '400.00'): PersonSettlement => ({
  member_id: 'm1', name: 'Shay', pays_on_day: 5, months, still_missing: missing,
})
const avaaz: PersonSettlement = {
  member_id: 'm2', name: 'Avaaz', pays_on_day: null, still_missing: '300.00',
  months: [{ month: '2026-12-01', pay_date: null, expected: null, received: '0.00' }],
}
const render = (settlements: PersonSettlement[]) =>
  renderWithProviders(
    <BudgetReportSettlements settlements={settlements} money={money} monthOf={(iso) => iso.slice(5, 7)} dayOf={(iso) => iso.slice(8, 10)} />,
  )

describe('BudgetReportSettlements', () => {
  it('shows nothing without people', () => {
    render([])
    expect(screen.queryByTestId('budget-report-settlements')).toBeNull()
  })

  it('a month: expected, received and what is still missing; no day means no forecast', () => {
    render([
      shay([{ month: '2026-12-01', pay_date: '2026-12-05', expected: '200.00', received: '200.00' }]),
      avaaz,
    ])
    const rows = screen.getAllByTestId('budget-report-settlement')
    expect(rows[0].querySelectorAll('td')[1].textContent).toContain('$200.00')
    expect(within(rows[0]).getByTestId('budget-report-settlement-missing').textContent).toContain('$400.00')
    expect(rows[1].querySelectorAll('td')[1].textContent).toBe('—')
    expect(within(rows[1]).getByTestId('budget-report-settlement-missing').textContent).toContain(
      t('budgetReport.settlements.noForecast'),
    )
  })

  it('several months: one cell per month, a month ahead has nothing received, a zero account is up to date', () => {
    render([
      shay(
        [
          { month: '2026-11-01', pay_date: '2026-11-05', expected: '200.00', received: '200.00' },
          { month: '2027-01-01', pay_date: '2027-01-05', expected: '600.00', received: null },
        ],
        '0.00',
      ),
    ])
    const cells = screen.getAllByTestId('budget-report-settlement-month')
    expect(cells).toHaveLength(2)
    expect(cells[1].textContent).toContain(t('budgetReport.settlements.ahead'))
    expect(screen.getByTestId('budget-report-settlement-missing').textContent).toBe(t('budgetReport.settlements.upToDate'))
  })

  it('what you paid a person shows in its own column, only when someone was paid', () => {
    render([
      shay([{ month: '2026-12-01', pay_date: '2026-12-05', expected: '200.00', received: '200.00', paid: '0.00' }]),
      { ...avaaz, months: [{ month: '2026-12-01', pay_date: null, expected: null, received: '8326.61', paid: '120.00' }] },
    ])
    expect(screen.getByText(t('budgetReport.settlements.paid'))).toBeTruthy()
    const paid = screen.getAllByTestId('budget-report-settlement-paid')
    expect(paid.map((c) => c.textContent)).toEqual(['—', '$120.00'])
  })

  it('no column of paid when nobody was paid', () => {
    render([shay([{ month: '2026-12-01', pay_date: '2026-12-05', expected: '200.00', received: '200.00', paid: '0.00' }])])
    expect(screen.queryByText(t('budgetReport.settlements.paid'))).toBeNull()
  })

  it('several months: a note under the month with what you paid', () => {
    render([
      shay([
        { month: '2026-11-01', pay_date: '2026-11-05', expected: '200.00', received: '200.00', paid: '0.00' },
        { month: '2026-12-01', pay_date: '2026-12-05', expected: '200.00', received: '0.00', paid: '75.50' },
      ]),
    ])
    expect(screen.getAllByTestId('budget-report-settlement-paid')).toHaveLength(1)
  })
})
