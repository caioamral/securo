import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { useAuth } from '@/contexts/auth-context'
import { groups as groupsApi } from '@/lib/api'
import type { Group, GroupMember } from '@/types'

/** Marks the one group that holds the people you split with. The group is
 *  found by this note, not by its name, so renaming it does nothing. */
export const PEOPLE_GROUP_NOTE = 'securo:people'

const PEOPLE_KEY = ['people-group'] as const

/** Only the people group, read without creating it. Needs no sign-in context,
 *  so a screen that merely shows names (the rules list) can read it, and can
 *  leave it off until it has a person to name. */
export function usePeopleGroup({ enabled = true }: { enabled?: boolean } = {}) {
  const { data: group = null, isLoading } = useQuery<Group | null>({
    queryKey: PEOPLE_KEY,
    queryFn: async () => {
      const all = await groupsApi.list(true)
      return all.find((g) => g.notes === PEOPLE_GROUP_NOTE) ?? null
    },
    enabled,
  })
  return { group, isLoading }
}

/** People you split with are members of one ordinary group, created the
 *  first time you add someone, so splitting needs no group set up. */
export function usePeople() {
  const { t } = useTranslation()
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const currency = user?.preferences?.currency_display ?? 'USD'

  const { group, isLoading } = usePeopleGroup()

  /** The group, created with you as its own member when it does not exist. */
  const ensureGroup = useCallback(async (): Promise<Group> => {
    const cached = queryClient.getQueryData<Group | null>(PEOPLE_KEY)
    if (cached) return cached
    const findExisting = async () =>
      (await groupsApi.list(true)).find((g) => g.notes === PEOPLE_GROUP_NOTE) ?? null
    let found = await findExisting()
    if (!found) {
      try {
        const created = await groupsApi.create({
          name: t('people.groupName'),
          kind: 'social',
          default_currency: currency,
          icon: 'users',
          notes: PEOPLE_GROUP_NOTE,
        })
        await groupsApi.members.create(created.id, { name: t('people.me'), is_self: true })
        found = await groupsApi.get(created.id)
      } catch (err) {
        // Two tabs creating it at once: the other one won, use that group.
        found = await findExisting()
        if (!found) throw err
      }
    }
    queryClient.setQueryData(PEOPLE_KEY, found)
    return found
  }, [currency, queryClient, t])

  const addPerson = useMutation({
    mutationFn: async (name: string): Promise<GroupMember> => {
      const g = await ensureGroup()
      return groupsApi.members.create(g.id, { name: name.trim() })
    },
    onSuccess: (member) => {
      // Show the new person at once; the refetch below confirms it.
      queryClient.setQueryData<Group | null>(PEOPLE_KEY, (g) =>
        g ? { ...g, members: [...g.members, member] } : g,
      )
      queryClient.invalidateQueries({ queryKey: PEOPLE_KEY })
      queryClient.invalidateQueries({ queryKey: ['people-balances'] })
    },
  })

  const members = group?.members ?? []
  return {
    group,
    isLoading,
    /** You, as a member of the people group, once it exists. */
    selfMember: members.find((m) => m.is_self) ?? null,
    /** Everyone you split with, not including you. */
    people: members.filter((m) => !m.is_self),
    ensureGroup,
    addPerson,
  }
}
