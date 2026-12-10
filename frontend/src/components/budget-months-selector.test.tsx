import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import { BudgetMonthsSelector, MAX_MONTHS } from '@/components/budget-months-selector'
import { renderWithProviders, t } from '@/test/utils'

function setup(months: string[]) {
  const onChange = vi.fn()
  const result = renderWithProviders(
    <BudgetMonthsSelector months={months} currentMonth="2026-10" singleLabel="October 2026" locale="en" onChange={onChange} />,
  )
  return { ...result, onChange }
}

describe('BudgetMonthsSelector', () => {
  it('shows the single month label, and a range with the count for several', () => {
    const single = setup(['2026-10'])
    expect(screen.getByRole('button', { name: /October 2026/ })).toBeInTheDocument()
    single.unmount()

    setup(['2026-10', '2026-11', '2026-12'])
    expect(screen.getByRole('button', { name: /\(3\)/ })).toBeInTheDocument()
  })

  it('applies the presets from the current month', async () => {
    const { user, onChange } = setup(['2026-10'])
    await user.click(screen.getByRole('button', { name: /October 2026/ }))
    await user.click(screen.getByRole('button', { name: t('budgets.nextMonthsPreset', { count: 3 }) }))
    expect(onChange).toHaveBeenLastCalledWith(['2026-10', '2026-11', '2026-12'])

    await user.click(screen.getByRole('button', { name: /October 2026/ }))
    await user.click(screen.getByRole('button', { name: t('budgets.onlyCurrentMonth') }))
    expect(onChange).toHaveBeenLastCalledWith(['2026-10'])
  })

  it('toggles months in the picker and applies them sorted', async () => {
    const { user, onChange } = setup(['2026-10'])
    await user.click(screen.getByRole('button', { name: /October 2026/ }))
    await user.click(screen.getByRole('button', { name: 'Mar' }))
    await user.click(screen.getByRole('button', { name: 'Jan' }))
    expect(screen.getByRole('button', { name: 'Mar' })).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: t('budgets.showMonths', { count: 3 }) }))
    expect(onChange).toHaveBeenCalledWith(['2026-01', '2026-03', '2026-10'])
  })

  it('unselects a month and disables applying an empty selection', async () => {
    const { user } = setup(['2026-10'])
    await user.click(screen.getByRole('button', { name: /October 2026/ }))
    await user.click(screen.getByRole('button', { name: 'Oct' }))
    expect(screen.getByRole('button', { name: t('budgets.showMonths', { count: 0 }) })).toBeDisabled()
  })

  it('stops adding months at the limit', async () => {
    // February 2026 to January 2027: the picker opens on 2026, where January is not picked.
    const full = Array.from({ length: MAX_MONTHS }, (_, i) => `${i === 11 ? 2027 : 2026}-${String((i + 1) % 12 + 1).padStart(2, '0')}`)
    const { user, onChange } = setup(full)
    await user.click(screen.getByRole('button', { name: /\(12\)/ }))
    await user.click(screen.getByRole('button', { name: 'Jan' }))
    expect(screen.getByRole('button', { name: 'Jan' })).toHaveAttribute('aria-pressed', 'false')
    await user.click(screen.getByRole('button', { name: t('budgets.showMonths', { count: MAX_MONTHS }) }))
    expect(onChange).toHaveBeenCalledWith(full)
  })
})
