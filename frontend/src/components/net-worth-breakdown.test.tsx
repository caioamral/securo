import { describe, expect, it } from 'vitest'
import { screen, within } from '@testing-library/react'

import { NetWorthBreakdown } from '@/components/net-worth-breakdown'
import { renderWithProviders, t } from '@/test/utils'
import type { ReportCompositionItem } from '@/types'

const item = (key: string, value: number, group: string, kind: string, offset = 0): ReportCompositionItem =>
  ({ key, label: key, value, color: '#000', group, kind, offset })

const money = (value: number) => `$${value.toFixed(2)}`
const kindName = (kind: string) => t(`reports.netWorthBars.kinds.${kind}`)

function show(composition: ReportCompositionItem[]) {
  const sum = (test: (i: ReportCompositionItem) => boolean) =>
    composition.filter(test).reduce((total, i) => total + i.value, 0)
  const gross = sum((i) => i.group !== 'liabilities')
  const liabilities = sum((i) => i.group === 'liabilities')
  return renderWithProviders(
    <NetWorthBreakdown
      composition={composition} gross={gross} liabilities={liabilities} netWorth={gross - liabilities}
      money={money} locale="en-US"
    />,
  )
}

describe('NetWorthBreakdown', () => {
  it('counts a financed house by the own part and leaves its loan out of the debts', async () => {
    const { user } = show([
      item('House', 600, 'assets', 'real_estate', 310),
      item('CD', 80, 'assets', 'fixed_income'),
      item('Bond', 30, 'assets', 'fixed_income'),
      item('Checking', 100, 'accounts', 'cash'),
      item('Mortgage', 310, 'liabilities', 'loan', 310),
      item('Visa', 20, 'liabilities', 'credit_card'),
    ])
    const house = screen.getByRole('button', {
      name: new RegExp(t('reports.netWorthBars.yourPart', { name: kindName('real_estate') }).replace(/[()]/g, '\\$&')),
    })
    expect(house).toHaveTextContent('$290.00 · 58.0%')
    expect(screen.queryByText(kindName('loan'))).not.toBeInTheDocument()
    expect(screen.getByText('$500.00')).toBeInTheDocument()
    expect(screen.getByText(t('reports.netWorthBars.otherDebts')).parentElement).toHaveTextContent('$-20.00')
    expect(screen.getByText(t('reports.netWorth')).parentElement).toHaveTextContent('$480.00')

    // Largest class first.
    expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual([
      expect.stringContaining('$290.00'), expect.stringContaining('$110.00'),
      expect.stringContaining('$100.00'), expect.stringContaining('$20.00'),
    ])

    await user.click(house)
    expect(house).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText(t('reports.netWorthBars.worthLessDebt', { worth: '$600.00', debt: '$310.00' }))).toBeInTheDocument()

    // Opening another class closes this one.
    await user.click(screen.getByRole('button', { name: new RegExp(kindName('fixed_income')) }))
    expect(house).toHaveAttribute('aria-expanded', 'false')
    const names = within(screen.getByText('CD').closest('ul')!).getAllByRole('listitem').map((li) => li.textContent)
    expect(names).toEqual(['CD$80.00', 'Bond$30.00'])
  })

  it('shows what a loan goes beyond its asset as a debt', () => {
    show([item('Car', 40, 'assets', 'vehicle', 40), item('Car loan', 50, 'liabilities', 'loan', 40)])
    expect(screen.getByRole('button', { name: new RegExp(kindName('loan')) })).toHaveTextContent('$10.00')
    expect(screen.getByText(t('reports.netWorth')).parentElement).toHaveTextContent('$-10.00')
  })

  it('has no debts section when nothing is owed', () => {
    show([item('Checking', 100, 'accounts', 'cash')])
    expect(screen.queryByText(t('reports.netWorthBars.debts'))).not.toBeInTheDocument()
    expect(screen.queryByText(t('reports.netWorthBars.otherDebts'))).not.toBeInTheDocument()
  })
})
