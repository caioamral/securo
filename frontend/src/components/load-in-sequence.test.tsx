import { act, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { LoadInSequence } from './load-in-sequence'

function Card({ name, wait }: { name: string; wait: number }) {
  useQuery({
    queryKey: ['seq', name],
    queryFn: () => new Promise((resolve) => setTimeout(() => resolve(name), wait)),
  })
  return <p>{name}</p>
}

describe('LoadInSequence', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  const mount = (waits: number[]) =>
    render(
      <QueryClientProvider client={new QueryClient()}>
        <LoadInSequence keys={[['seq']]}>
          {waits.map((wait, i) => (
            <Card key={i} name={`card ${i}`} wait={wait} />
          ))}
        </LoadInSequence>
      </QueryClientProvider>,
    )

  it('shows the next card only after the one before has its answer', async () => {
    mount([1000, 1000, 1000])
    await act(() => vi.advanceTimersByTimeAsync(100))
    expect(screen.getByText('card 0')).toBeTruthy()
    expect(screen.queryByText('card 1')).toBeNull()
    await act(() => vi.advanceTimersByTimeAsync(1100))
    expect(screen.getByText('card 1')).toBeTruthy()
    expect(screen.queryByText('card 2')).toBeNull()
    await act(() => vi.advanceTimersByTimeAsync(1100))
    expect(screen.getByText('card 2')).toBeTruthy()
  })

  it('does not hold the rest back for a card that takes too long', async () => {
    mount([60000, 10])
    await act(() => vi.advanceTimersByTimeAsync(100))
    expect(screen.queryByText('card 1')).toBeNull()
    await act(() => vi.advanceTimersByTimeAsync(6000))
    expect(screen.getByText('card 1')).toBeTruthy()
  })
})
