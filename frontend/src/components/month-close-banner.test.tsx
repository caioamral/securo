import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { MonthCloseBanner } from '@/components/month-close-banner'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { renderWithProviders } from '@/test/utils'

const api = vi.hoisted(() => ({ budgets: { closePending: vi.fn() } }))
const workspace = vi.hoisted(() => ({ canWrite: true }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))

function render(ui: React.ReactElement) {
  const value = { current: { id: 'w' }, canWrite: workspace.canWrite, hasModule: () => true }
  return renderWithProviders(
    <WorkspaceContext.Provider value={value as unknown as React.ContextType<typeof WorkspaceContext>}>{ui}</WorkspaceContext.Provider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  workspace.canWrite = true
})

describe('MonthCloseBanner', () => {
  it('links to the closing steps of the pending month', async () => {
    api.budgets.closePending.mockResolvedValue({ month: '2026-11-01' })
    render(<MonthCloseBanner />)
    const link = await screen.findByRole('link', { name: 'Close November 2026' })
    expect(link).toHaveAttribute('href', '/budgets/close/2026-11')
    expect(screen.queryByRole('button', { name: 'Not now' })).not.toBeInTheDocument()
  })

  it('can be put off on the dashboard, for that month', async () => {
    api.budgets.closePending.mockResolvedValue({ month: '2026-11-01' })
    const user = userEvent.setup()
    render(<MonthCloseBanner dismissible />)
    await user.click(await screen.findByRole('button', { name: 'Not now' }))
    expect(screen.queryByRole('link', { name: /Close November/ })).not.toBeInTheDocument()
    expect(localStorage.getItem('securo:month-close-dismissed:w:2026-11')).toBe('1')
  })

  it('shows nothing with no month pending, or to a viewer', async () => {
    api.budgets.closePending.mockResolvedValue({ month: null })
    render(<MonthCloseBanner />)
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    workspace.canWrite = false
    render(<MonthCloseBanner />)
    expect(api.budgets.closePending).toHaveBeenCalledTimes(1)
  })
})
