import { screen, waitFor } from '@testing-library/react'
import { AxiosError, AxiosHeaders } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import DemoPage from '@/pages/demo'
import { DEMO_SESSION_KEY, DEMO_TOUR_KEY } from '@/lib/demo-session'
import { renderWithProviders, t } from '@/test/utils'

const auth = vi.hoisted(() => ({
  token: null as string | null,
  user: null as { is_demo?: boolean } | null,
  isLoading: false,
  loginWithToken: vi.fn(),
}))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => auth }))

const api = vi.hoisted(() => ({ start: vi.fn() }))
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  demo: { start: api.start },
}))

const navigate = vi.hoisted(() => vi.fn())
vi.mock('react-router-dom', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router-dom')>()),
  useNavigate: () => navigate,
}))

function refusal(status: number, detail?: unknown) {
  const error = new AxiosError('refused')
  error.response = {
    status,
    statusText: '',
    headers: {},
    config: { headers: new AxiosHeaders() },
    data: { detail },
  }
  return error
}

beforeEach(() => {
  auth.token = null
  auth.user = null
  auth.isLoading = false
  localStorage.clear()
})

afterEach(() => {
  vi.resetAllMocks()
})

describe('DemoPage (ADR 0101)', () => {
  it('opens a demo, keeps its session and goes to the dashboard', async () => {
    api.start.mockResolvedValue({ access_token: 'demo-token', expires_at: '2026-12-12T00:00:00Z' })

    renderWithProviders(<DemoPage />)

    expect(screen.getByText(t('demo.preparing'))).toBeInTheDocument()
    await waitFor(() => expect(auth.loginWithToken).toHaveBeenCalledWith('demo-token'))
    expect(api.start).toHaveBeenCalledTimes(1)
    expect(api.start).toHaveBeenCalledWith('pt-BR')
    expect(localStorage.getItem(DEMO_SESSION_KEY)).toBe('1')
    expect(navigate).toHaveBeenCalledWith('/comecar/transactions', { replace: true })
  })

  it('skips the tour for a browser that has already seen it', async () => {
    localStorage.setItem(DEMO_TOUR_KEY, '1')
    api.start.mockResolvedValue({ access_token: 'demo-token', expires_at: '2026-12-12T00:00:00Z' })
    renderWithProviders(<DemoPage />)
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/', { replace: true }))
  })

  it('keeps the demo this browser already has', () => {
    auth.token = 'existing'
    auth.user = { is_demo: true }

    renderWithProviders(<DemoPage />)

    expect(api.start).not.toHaveBeenCalled()
    expect(navigate).toHaveBeenCalledWith('/', { replace: true })
  })

  it('says when the demo is full', async () => {
    api.start.mockRejectedValue(refusal(503, { code: 'full', message: 'full' }))

    renderWithProviders(<DemoPage />)

    expect(await screen.findByText(t('demo.failure.full'))).toBeInTheDocument()
    expect(screen.getByRole('link', { name: t('demo.backToLogin') })).toHaveAttribute('href', '/login')
  })

  it('says when this address started too many demos', async () => {
    api.start.mockRejectedValue(refusal(429))

    renderWithProviders(<DemoPage />)

    expect(await screen.findByText(t('demo.failure.busy'))).toBeInTheDocument()
  })
})
