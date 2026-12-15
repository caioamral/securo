import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

/** The longest a heavy card waits for the page's main figures before it asks anyway. */
const LONGEST_WAIT_MS = 4000

/**
 * True once no query under `key` is still loading its first answer (or after a
 * few seconds, so a card never waits forever). On a small host the API answers
 * one heavy read at a time, so the cards that take longest ask after the figures
 * the person looks at first, instead of in front of them. Where there is no such
 * query on the page, it is true at once.
 */
export function useAfterPrimary(key: readonly unknown[]): boolean {
  const queryClient = useQueryClient()
  const loading = () =>
    queryClient.getQueryCache().findAll({ queryKey: key }).some((query) => query.state.status === 'pending')
  const [ready, setReady] = useState(() => !loading())

  useEffect(() => {
    if (ready) return
    const cache = queryClient.getQueryCache()
    const unsubscribe = cache.subscribe(() => {
      if (!loading()) setReady(true)
    })
    const timer = setTimeout(() => setReady(true), LONGEST_WAIT_MS)
    return () => {
      unsubscribe()
      clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, queryClient])

  return ready
}
