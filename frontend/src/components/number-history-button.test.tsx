import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { NumberHistoryButton } from '@/components/number-history-button'
import { percentMoved } from '@/lib/number-history'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({ numberHistory: { list: vi.fn() } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ current: { id: 'ws-1' }, canWrite: true }) }))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => ({ user: { preferences: { currency_display: 'BRL' } } }) }))

const record = (at: string, scope: string, changes: { name: string; before: string; after: string }[], code = false) => ({
  view: 'get_card_recurring', question: { scope }, question_key: scope, recorded_at: at,
  code_version: 'c', data_version: 'd', values: {}, changes, code_changed: code,
})

describe('percentMoved', () => {
  it('is a share of what the figure was, and none when it was zero', () => {
    expect(percentMoved({ before: '100.00', after: '130.00' })).toBe(30)
    expect(percentMoved({ before: '10', after: '7' })).toBe(-30)
    expect(percentMoved({ before: '0', after: '5' })).toBeNull()
  })
})

describe('NumberHistoryButton', () => {
  it('asks for nothing until it is opened, then lists the moves of this scope and tab', async () => {
    api.numberHistory.list.mockResolvedValue({
      workspace_id: 'ws-1', variation_percent: 20, next_before: null,
      records: [
        record('2026-12-18T10:00:00Z', 'all', [
          { name: 'habits_monthly_active', before: '100.00', after: '150.00' },
          { name: 'subscriptions_active', before: '4', after: '5' },
        ], true),
        record('2026-12-17T10:00:00Z', 'mine', [{ name: 'habits_monthly_active', before: '1', after: '2' }]),
      ],
    })
    const { user } = renderWithProviders(<NumberHistoryButton view="get_card_recurring" scope="all" only="habits_" />)

    expect(api.numberHistory.list).not.toHaveBeenCalled()
    await user.click(screen.getByTestId('number-history-button'))

    expect(await screen.findByText(t('numberHistory.figures.habits_monthly_active'))).toBeInTheDocument()
    expect(api.numberHistory.list).toHaveBeenCalledTimes(1)
    expect(api.numberHistory.list).toHaveBeenCalledWith('get_card_recurring')
    expect(screen.getByText('R$100.00')).toBeInTheDocument()
    expect(screen.getByText('R$150.00')).toBeInTheDocument()
    expect(screen.getByText(t('numberHistory.variation', { percent: '+50' }))).toBeInTheDocument()
    expect(screen.getByText(t('numberHistory.deploy'))).toBeInTheDocument()
    // The other tab's figure and the other scope's record stay out.
    expect(screen.queryByText(t('numberHistory.figures.subscriptions_active'))).not.toBeInTheDocument()
    expect(screen.queryByText('R$2.00')).not.toBeInTheDocument()
  })

  it('says so when nothing was kept', async () => {
    api.numberHistory.list.mockResolvedValue({ workspace_id: 'ws-1', variation_percent: 20, next_before: null, records: [] })
    const { user } = renderWithProviders(<NumberHistoryButton view="get_installments" />)
    await user.click(screen.getByTestId('number-history-button'))
    await waitFor(() => expect(screen.getByText(t('numberHistory.empty'))).toBeInTheDocument())
  })
})
