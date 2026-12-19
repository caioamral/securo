import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useAfterPrimary } from './use-after-primary'

function setup() {
  const queryClient = new QueryClient()
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
  return { queryClient, wrapper }
}

afterEach(() => vi.useRealTimers())

describe('useAfterPrimary', () => {
  it('is ready at once when nothing under the key is loading', () => {
    const { wrapper } = setup()
    const { result } = renderHook(() => useAfterPrimary(['dashboard', 'summary']), { wrapper })
    expect(result.current).toBe(true)
  })

  it('waits for the main query and then turns ready', async () => {
    const { queryClient, wrapper } = setup()
    let resolve: (value: string) => void = () => {}
    const promise = new Promise<string>((done) => { resolve = done })
    void queryClient.prefetchQuery({ queryKey: ['dashboard', 'summary', 'm'], queryFn: () => promise })
    const { result } = renderHook(() => useAfterPrimary(['dashboard', 'summary']), { wrapper })
    expect(result.current).toBe(false)
    await act(async () => {
      resolve('done')
      await promise
    })
    expect(result.current).toBe(true)
  })

  it('stops waiting after a few seconds', () => {
    vi.useFakeTimers()
    const { queryClient, wrapper } = setup()
    void queryClient.prefetchQuery({ queryKey: ['dashboard', 'summary', 'm'], queryFn: () => new Promise(() => {}) })
    const { result } = renderHook(() => useAfterPrimary(['dashboard', 'summary']), { wrapper })
    expect(result.current).toBe(false)
    act(() => { vi.advanceTimersByTime(4100) })
    expect(result.current).toBe(true)
  })
})
