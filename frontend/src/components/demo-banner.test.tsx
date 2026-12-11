import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { DemoBanner } from '@/components/demo-banner'
import { renderWithProviders, t } from '@/test/utils'

const auth = vi.hoisted(() => ({ user: null as { is_demo?: boolean } | null, logout: vi.fn() }))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => auth }))


afterEach(() => {
  vi.resetAllMocks()
  auth.user = null
})

describe('DemoBanner (ADR 0101)', () => {
  it('shows nothing to a real account', () => {
    auth.user = { is_demo: false }
    renderWithProviders(<DemoBanner />)
    expect(screen.queryByText(t('demo.bannerTitle'))).not.toBeInTheDocument()
  })

  it('tells a visitor the data is fictional and starts over on request', async () => {
    auth.user = { is_demo: true }
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, assign })
    const user = userEvent.setup()
    renderWithProviders(<DemoBanner />)

    expect(screen.getByText(t('demo.bannerTitle'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: t('demo.restart') }))

    expect(auth.logout).toHaveBeenCalled()
    expect(assign).toHaveBeenCalledWith('/demo')
    vi.unstubAllGlobals()
  })
})
