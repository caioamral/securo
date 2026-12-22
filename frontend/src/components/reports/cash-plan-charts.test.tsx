import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { CashPlanBalanceChart, CashPlanInOutChart, type MonthFlow } from '@/components/reports/cash-plan-charts'
import { renderWithProviders, t } from '@/test/utils'

const privacy = vi.hoisted(() => ({ on: false }))

vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
}))

vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: privacy.on, MASK: '••••' }),
}))

const money = (v: string | number | null | undefined) => (privacy.on ? '••••' : `$${Number(v ?? 0)}`)

beforeEach(() => {
  privacy.on = false
})

type Segment = { y: number; height: number; rounded: boolean }
type Column = { x: number; width: number; inflow?: Segment; outflow?: Segment }

function renderInOut(flows: Array<[month: string, inflow: number, outflow: number]>) {
  const months: MonthFlow[] = flows.map(([month, inflow, outflow]) => ({ month, inflow, outflow }))
  renderWithProviders(<CashPlanInOutChart months={months} currency="USD" money={money} start="start" />)
  // The first wrapper is the fixed axis; the one with bars in it is the plot.
  return waitFor(() => {
    const found = Array.from(screen.getByTestId('cash-plan-in-out').querySelectorAll<HTMLElement>('.recharts-wrapper'))
      .find((wrapper) => wrapper.querySelector('.recharts-bar-rectangle path'))
    expect(found).toBeDefined()
    return found!
  })
}

const zeroLine = (chart: HTMLElement) => Number(chart.querySelector('.recharts-reference-line-line')!.getAttribute('y1'))

function columns(chart: HTMLElement): Column[] {
  const byX = new Map<number, Column>()
  for (const path of chart.querySelectorAll('.recharts-bar-rectangle path')) {
    const x = Number(path.getAttribute('x'))
    const column = byX.get(x) ?? { x, width: Number(path.getAttribute('width')) }
    // Recharts draws a downward bar with a negative height; normalise to a top edge.
    const y = Number(path.getAttribute('y'))
    const height = Number(path.getAttribute('height'))
    const segment = { y: Math.min(y, y + height), height: Math.abs(height), rounded: path.getAttribute('d')!.includes('A') }
    if (path.getAttribute('fill') === 'var(--chart-income)') column.inflow = segment
    else column.outflow = segment
    byX.set(x, column)
  }
  return [...byX.values()].sort((a, b) => a.x - b.x)
}

// jsdom has no layout: give the chart a box so Recharts can map the pointer.
async function hover(chart: HTMLElement, column: Column) {
  Object.defineProperties(chart, {
    offsetWidth: { configurable: true, value: 800 },
    offsetHeight: { configurable: true, value: 300 },
    getBoundingClientRect: { configurable: true, value: () => DOMRect.fromRect({ width: 800, height: 300 }) },
  })
  fireEvent.mouseMove(chart, { clientX: column.x + column.width / 2, clientY: 100 })
  const tooltip = chart.querySelector<HTMLElement>('.recharts-tooltip-wrapper')!
  await waitFor(() => expect(tooltip).not.toBeEmptyDOMElement())
  return tooltip
}

describe('CashPlanInOutChart', () => {
  it('ends each column at what the month left: above zero, below it or on it', async () => {
    const chart = await renderInOut([
      ['2026-10-01', 3000, 2500],
      ['2026-11-01', 2500, 3000],
      ['2026-12-01', 2000, 2000],
    ])

    const zero = zeroLine(chart)
    const [surplus, deficit, breakEven] = columns(chart)
    const pxPerUnit = surplus.inflow!.height / 3000
    expect(surplus.inflow!.y).toBeCloseTo(zero - 500 * pxPerUnit)
    expect(deficit.inflow!.y).toBeCloseTo(zero + 500 * pxPerUnit)
    expect(breakEven.inflow!.y).toBeCloseTo(zero)
    // In and out keep their own lengths, one right under the other.
    expect(surplus.outflow!.y).toBeCloseTo(surplus.inflow!.y + surplus.inflow!.height)
    expect(surplus.inflow!.height / surplus.outflow!.height).toBeCloseTo(3000 / 2500)
  })

  it('keeps the scale in sight, on the axis that stays put while the months scroll', async () => {
    await renderInOut([['2026-10-01', 3000, 2500]])

    const axis = screen.getByTestId('cash-plan-in-out').querySelector('.recharts-wrapper')!
    await waitFor(() => expect(axis.querySelectorAll('.recharts-yAxis-tick-labels text').length).toBeGreaterThan(1))
    // Zero is what a column's top is read against.
    expect([...axis.querySelectorAll('.recharts-yAxis-tick-labels text')].map((el) => el.textContent)).toContain('0')
  })

  it('rounds whichever segment ends at the net', async () => {
    const chart = await renderInOut([
      ['2026-10-01', 3000, 2500],
      ['2026-11-01', 0, 1000],
    ])

    const [mixed, outflowOnly] = columns(chart)
    expect(mixed.inflow!.rounded).toBe(true)
    expect(mixed.outflow!.rounded).toBe(false)
    expect(outflowOnly.outflow!.rounded).toBe(true)
  })

  it('says what came in, went out and was left in the tooltip', async () => {
    const chart = await renderInOut([['2026-10-01', 2500, 3000]])

    const tooltip = await hover(chart, columns(chart)[0])

    expect(within(tooltip).getByText(`${t('cashPlan.inTitle')}: $2500`)).toBeInTheDocument()
    expect(within(tooltip).getByText(`${t('cashPlan.outTitle')}: $3000`)).toBeInTheDocument()
    expect(within(tooltip).getByText(`${t('cashPlan.result')}: $-500`)).toHaveStyle({ color: 'var(--chart-expense)' })
  })

  it('shows no amount in privacy mode', async () => {
    privacy.on = true
    const chart = await renderInOut([['2026-10-01', 3000, 2500]])

    const tooltip = await hover(chart, columns(chart)[0])

    expect(tooltip).not.toHaveTextContent('$')
    expect(screen.getByTestId('cash-plan-in-out')).not.toHaveTextContent(/\d+K/)
  })
})

describe('CashPlanBalanceChart', () => {
  it('draws what was held and, dashed, what is projected', async () => {
    renderWithProviders(
      <CashPlanBalanceChart
        points={[
          { date: '2026-11-30', actual: 100, projected: null },
          { date: '2026-12-01', actual: 120, projected: 120 },
          { date: '2026-12-02', actual: null, projected: 90 },
        ]}
        today="2026-12-01"
        currency="USD"
        money={money}
      />,
    )

    const chart = screen.getByTestId('cash-plan-balance')
    await waitFor(() => expect(chart.querySelectorAll('.recharts-line-curve')).toHaveLength(2))
    expect(chart.querySelectorAll('.recharts-line-curve[stroke-dasharray="5 4"]')).toHaveLength(1)
    expect(chart.querySelector('.recharts-line-dots')).toBeNull()
  })
})
