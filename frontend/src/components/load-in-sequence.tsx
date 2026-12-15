import { useEffect, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'

/** The longest one step waits for the one before it before the next goes anyway. */
const LONGEST_STEP_MS = 6000
/** Lets the step just shown register its queries before looking for pending ones. */
const SETTLE_MS = 50

/**
 * Shows its children one after the other: the next mounts, and so asks the API
 * for its figures, when no query under `keys` is still loading its first
 * answer. A tab with many heavy cards otherwise asks for all of them at once,
 * and on a small host they share one processor, so every card waits as long as
 * the slowest. In a row, each card appears as soon as its own answer is in.
 * A step that takes too long does not hold the rest back.
 */
export function LoadInSequence({
  children,
  keys,
  placeholderHeight = 160,
}: {
  children: ReactNode[]
  keys: readonly (readonly unknown[])[]
  placeholderHeight?: number
}) {
  const queryClient = useQueryClient()
  const total = children.length
  const [shown, setShown] = useState(0)

  useEffect(() => {
    if (shown >= total) return
    const cache = queryClient.getQueryCache()
    const pending = () =>
      keys.some((key) => cache.findAll({ queryKey: key }).some((query) => query.state.status === 'pending'))
    let settled = false
    const next = () => {
      if (settled) return
      settled = true
      setShown((value) => value + 1)
    }
    let timer: ReturnType<typeof setTimeout> | undefined
    const check = () => {
      clearTimeout(timer)
      timer = setTimeout(() => {
        if (!pending()) next()
      }, SETTLE_MS)
    }
    const unsubscribe = cache.subscribe(check)
    check()
    const longest = setTimeout(next, LONGEST_STEP_MS)
    return () => {
      unsubscribe()
      clearTimeout(timer)
      clearTimeout(longest)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown, total, queryClient])

  return (
    <>
      {children.slice(0, shown)}
      {shown < total && <div style={{ minHeight: placeholderHeight }} aria-hidden="true" />}
    </>
  )
}
