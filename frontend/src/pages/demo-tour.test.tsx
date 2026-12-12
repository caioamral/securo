import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import DemoTourPage from '@/pages/demo-tour'
import { DEMO_TOUR_KEY } from '@/lib/demo-session'
import { renderWithProviders, t } from '@/test/utils'

const auth = vi.hoisted(() => ({ user: null as { is_demo?: boolean; preferences?: object } | null }))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => auth }))

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  accounts: { list: vi.fn().mockResolvedValue([{ id: 'a', name: 'Conta Corrente', display_name: null, balance: 100 }]) },
  assets: { list: vi.fn().mockResolvedValue([]) },
  transactions: { list: vi.fn().mockResolvedValue({ items: [], total: 10, page: 1, limit: 1 }) },
}))

beforeEach(() => {
  localStorage.clear()
  window.matchMedia = ((q: string) => ({ matches: true, media: q, addEventListener() {}, removeEventListener() {} })) as never
})

describe('DemoTourPage (ADR 0112)', () => {
  it('plays the first step for a demo visitor who has not seen it', async () => {
    auth.user = { is_demo: true, preferences: { currency_display: 'BRL' } }
    renderWithProviders(<DemoTourPage />, { route: '/demo/tour' })
    expect(screen.getByText(t('demoTour.steps.accounts.title'))).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('Conta Corrente')).toBeInTheDocument())
  })

  it('leaves for the dashboard once the browser has seen it', () => {
    auth.user = { is_demo: true }
    localStorage.setItem(DEMO_TOUR_KEY, '1')
    renderWithProviders(<DemoTourPage />, { route: '/demo/tour' })
    expect(screen.queryByText(t('demoTour.steps.accounts.title'))).not.toBeInTheDocument()
  })

  it('is closed to anyone who is not a demo visitor', () => {
    auth.user = { is_demo: false }
    renderWithProviders(<DemoTourPage />, { route: '/demo/tour' })
    expect(screen.queryByText(t('demoTour.steps.accounts.title'))).not.toBeInTheDocument()
  })
})
