import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import { CashflowSankey } from '@/components/reports/CashflowSankey'
import { renderWithProviders } from '@/test/utils'
import type { ReportCompositionItem } from '@/types'

function item(group: string, key: string, label: string, value: number): ReportCompositionItem {
  return { group, key, label, value, color: '#000000' }
}

function render(composition: ReportCompositionItem[], onSelect?: (items: ReportCompositionItem[]) => void) {
  return renderWithProviders(
    <CashflowSankey composition={composition} currency="USD" locale="en-US" onSelect={onSelect} />,
  )
}

// The chart only lays out with a measured width, which jsdom never has, so
// these tests read the accessible table the component renders from the same
// nodes.
describe('CashflowSankey investment withdrawals (#1418)', () => {
  it('draws a withdrawal as a source, so spending it is no deficit', () => {
    render([
      item('income', 'salary', 'Salary', 1000),
      item('withdrawals', 'invest', 'Investments', 500),
      item('expenses', 'rent', 'Rent', 1400),
    ])

    expect(screen.getByText('Investment withdrawals')).toBeInTheDocument()
    expect(screen.queryByText('Deficit')).not.toBeInTheDocument()
    expect(screen.getByText('Surplus')).toBeInTheDocument()
  })

  it('folds every withdrawal category into one node', () => {
    render([
      item('income', 'salary', 'Salary', 1000),
      item('withdrawals', 'stocks', 'Stocks', 200),
      item('withdrawals', 'bonds', 'Bonds', 300),
      item('expenses', 'rent', 'Rent', 900),
    ])

    expect(screen.getAllByText('Investment withdrawals')).toHaveLength(1)
    expect(screen.queryByText('Stocks')).not.toBeInTheDocument()
    expect(screen.queryByText('Bonds')).not.toBeInTheDocument()
  })

  it('still shows a deficit the withdrawals do not cover', () => {
    render([
      item('income', 'salary', 'Salary', 1000),
      item('withdrawals', 'invest', 'Investments', 100),
      item('expenses', 'rent', 'Rent', 1400),
    ])

    expect(screen.getByText('Deficit')).toBeInTheDocument()
  })

  it('charts a month with only a withdrawal', () => {
    render([item('withdrawals', 'invest', 'Investments', 100)])

    expect(screen.queryByText('No data available for this period')).not.toBeInTheDocument()
    expect(screen.getByText('Investment withdrawals')).toBeInTheDocument()
  })
})

describe('CashflowSankey accessible table (#252)', () => {
  it('clips the table with a wrapper, so it cannot widen the page on a phone', () => {
    render([
      item('income', 'salary', 'Salary', 1000),
      item('expenses', 'rent', 'Rent', 900),
    ])

    const table = screen.getByRole('table')
    // `overflow` does not clip a table box: with `sr-only` on the table itself
    // the cells kept their natural width and the Reports page measured 504px
    // on a 390px screen. The wrapper is what keeps it off the layout.
    expect(table).not.toHaveClass('sr-only')
    expect(table.parentElement).toHaveClass('sr-only')
  })
})

describe('CashflowSankey opened by its nodes (ADR 0221)', () => {
  afterEach(() => vi.restoreAllMocks())
  // jsdom measures nothing: give the box a width, so the diagram is drawn.
  const drawn = () =>
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ width: 900 } as DOMRect)

  it('hands over the item of a node, by click and by keyboard', async () => {
    drawn()
    const onSelect = vi.fn()
    const salary = item('income', 'salary', 'Salary', 1000)
    const rent = item('expenses', 'rent', 'Rent', 400)
    const { user } = render([salary, rent], onSelect)

    await user.click(screen.getByRole('button', { name: /^Rent/ }))
    expect(onSelect.mock.lastCall?.[0].map((i: ReportCompositionItem) => i.key)).toEqual(['rent'])

    screen.getByRole('button', { name: /^Salary/ }).focus()
    await user.keyboard('{Enter}')
    expect(onSelect.mock.lastCall?.[0].map((i: ReportCompositionItem) => i.key)).toEqual(['salary'])
    // What is left over is no category: there is nothing to open.
    expect(screen.queryByRole('button', { name: /^Surplus/ })).not.toBeInTheDocument()
  })

  it('hands over every category folded into Other', async () => {
    drawn()
    const onSelect = vi.fn()
    const spending = Array.from({ length: 12 }, (_, i) => item('expenses', `c${i}`, `Category ${i}`, 100 - i))
    const { user } = render([item('income', 'salary', 'Salary', 5000), ...spending], onSelect)

    await user.click(screen.getByRole('button', { name: /^Other/ }))

    expect(onSelect.mock.lastCall?.[0].map((i: ReportCompositionItem) => i.key)).toEqual(['c8', 'c9', 'c10', 'c11'])
  })

  it('stays an image, with nothing to press, when nothing opens', () => {
    drawn()
    render([item('income', 'salary', 'Salary', 1000)])

    expect(screen.getByRole('img')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})

describe('CashflowSankey money that moved in', () => {
  it('draws each under its own name and counts it as covering the month', () => {
    render([
      item('moved_in', 'loan', 'Loan repaid', 300),
      item('moved_in', 'refund', 'Company refund', 200),
      item('expenses', 'rent', 'Rent', 500),
    ])

    expect(screen.getByText('Loan repaid')).toBeInTheDocument()
    expect(screen.getByText('Company refund')).toBeInTheDocument()
    expect(screen.queryByText('Deficit')).not.toBeInTheDocument()
    expect(screen.queryByText('Surplus')).not.toBeInTheDocument()
  })
})
