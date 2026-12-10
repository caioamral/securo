import { useCallback, useMemo, useSyncExternalStore } from 'react'

// "Not this" is kept in this browser, per workspace: a hint about what to
// show, not data, so it needs no table and no migration. Subscriptions and
// habits share the list (their keys never collide), and every component that
// reads it sees a change at once.
const storageKey = (workspaceId: string | null | undefined) =>
  `securo.cardRecurring.hidden.${workspaceId ?? 'none'}`

const listeners = new Set<() => void>()

function subscribe(listener: () => void) {
  listeners.add(listener)
  window.addEventListener('storage', listener)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', listener)
  }
}

function parse(raw: string): Set<string> {
  try {
    return new Set(JSON.parse(raw) as string[])
  } catch {
    return new Set()
  }
}

export function useHiddenCardRecurring(workspaceId: string | null | undefined) {
  const key = storageKey(workspaceId)
  const raw = useSyncExternalStore(subscribe, () => localStorage.getItem(key) ?? '[]')
  const hidden = useMemo(() => parse(raw), [raw])
  const toggle = useCallback(
    (itemKey: string) => {
      const next = parse(localStorage.getItem(key) ?? '[]')
      if (next.has(itemKey)) next.delete(itemKey)
      else next.add(itemKey)
      localStorage.setItem(key, JSON.stringify([...next]))
      listeners.forEach((l) => l())
    },
    [key],
  )
  return { hidden, toggle }
}
