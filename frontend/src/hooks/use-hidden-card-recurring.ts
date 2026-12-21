import { useCallback, useEffect } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { useTranslation } from 'react-i18next'

import { recurring as recurringApi } from '@/lib/api'
import type { CardRecurringResponse } from '@/types'

// "Not this" is kept on the server, per workspace (ADR 0207), and comes back as
// `hidden` on each item of the card-recurring list, so it follows the person to
// any browser. Before that it lived in this browser's localStorage; a list left
// there is sent once to the server and then dropped.
const legacyKey = (workspaceId: string) => `securo.cardRecurring.hidden.${workspaceId}`

const migrating = new Set<string>()

function readLegacy(workspaceId: string): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(legacyKey(workspaceId)) ?? '[]')
    return Array.isArray(raw) ? raw.filter((k): k is string => typeof k === 'string' && k !== '') : []
  } catch {
    return []
  }
}

export function useHiddenCardRecurring(workspaceId: string | null | undefined) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()

  const mutation = useMutation({
    mutationFn: ({ keys, hidden }: { keys: string[]; hidden: boolean }) =>
      recurringApi.setHidden(keys, hidden),
    // The row moves at once; the list is read again once the server answers.
    onMutate: async ({ keys, hidden }) => {
      await queryClient.cancelQueries({ queryKey: ['card-recurring'] })
      const before = queryClient.getQueriesData<CardRecurringResponse>({ queryKey: ['card-recurring'] })
      const set = new Set(keys)
      queryClient.setQueriesData<CardRecurringResponse>({ queryKey: ['card-recurring'] }, (old) =>
        old?.items ? { ...old, items: old.items.map((i) => (set.has(i.key) ? { ...i, hidden } : i)) } : old,
      )
      return { before }
    },
    onError: (_err, _vars, ctx) => {
      ctx?.before.forEach(([key, data]) => queryClient.setQueryData(key, data))
      toast.error(t('common.error'))
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['card-recurring'] }),
  })

  useEffect(() => {
    if (!workspaceId || migrating.has(workspaceId)) return
    const keys = readLegacy(workspaceId)
    if (keys.length === 0) {
      localStorage.removeItem(legacyKey(workspaceId))
      return
    }
    migrating.add(workspaceId)
    recurringApi
      .setHidden(keys, true)
      .then(() => {
        localStorage.removeItem(legacyKey(workspaceId))
        return queryClient.invalidateQueries({ queryKey: ['card-recurring'] })
      })
      .catch(() => {
        // A viewer cannot write; the list stays here for an editor's browser.
      })
      .finally(() => migrating.delete(workspaceId))
  }, [workspaceId, queryClient])

  const setHidden = useCallback((key: string, hidden: boolean) => mutation.mutate({ keys: [key], hidden }), [mutation])
  return { setHidden }
}
