import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Plus, Trash2 } from 'lucide-react'

import { groups as groupsApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { localDateString } from '@/lib/date-utils'
import { formatCurrency } from '@/lib/format'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePeople } from '@/hooks/use-people'
import { useWorkspace } from '@/contexts/workspace-context'
import type { GroupBalanceLine, GroupMember } from '@/types'
import { PageHeader } from '@/components/page-header'
import { SplitTabs } from '@/components/split-tabs'
import { DeleteConfirmationDialog } from '@/components/delete-confirmation-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'

/** Who owes you what: every person you split with and the balance between you. */
export default function PeoplePage() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const queryClient = useQueryClient()
  const { canWrite } = useWorkspace()
  const { group, selfMember, people, isLoading, addPerson } = usePeople()
  const [newName, setNewName] = useState('')
  const [settling, setSettling] = useState<{ person: GroupMember; line: GroupBalanceLine } | null>(null)
  const [settleAmount, setSettleAmount] = useState('')
  const [deleting, setDeleting] = useState<GroupMember | null>(null)

  // The server refuses while the person is on a split or a payment.
  const remove = useMutation({
    mutationFn: (person: GroupMember) => groupsApi.members.delete(group!.id, person.id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['people-group'] })
      queryClient.invalidateQueries({ queryKey: ['people-balances'] })
      toast.success(t('people.deleted', 'Pessoa apagada'))
      setDeleting(null)
    },
    onError: (err: unknown) => {
      const status = (err as { response?: { status?: number } })?.response?.status
      toast.error(
        status === 409
          ? t('people.deleteInUse', 'Essa pessoa está em transações ou pagamentos, então não pode ser apagada.')
          : t('common.error'),
      )
      setDeleting(null)
    },
  })

  // The day of the month a person pays what they owe (ADR 0175): the cash plan
  // counts it on that day; with none, it is listed apart and never projected.
  const setPaysOnDay = useMutation({
    mutationFn: ({ person, ...fields }: { person: GroupMember; day?: number | null; until?: number | null }) =>
      groupsApi.members.update(group!.id, person.id, {
        ...('day' in fields ? { pays_on_day: fields.day } : {}),
        ...('until' in fields ? { charges_until_day: fields.until } : {}),
      }),
    onSuccess: () => {
      for (const key of ['people-group', 'cash-plan', 'forecast', 'dashboard', 'reports']) {
        queryClient.invalidateQueries({ queryKey: [key] })
      }
    },
    onError: () => toast.error(t('common.error')),
  })

  const { data: balances } = useQuery({
    queryKey: ['people-balances', group?.id],
    queryFn: () => groupsApi.balances(group!.id),
    enabled: !!group,
  })

  const linesOf = (memberId: string) =>
    (balances?.lines ?? []).filter((l) => l.member_id === memberId && Math.abs(Number(l.amount)) >= 0.005)

  // Money owed to you, and money you owe, each in the group's currency.
  const totals = useMemo(() => {
    let owedToYou = 0
    let youOwe = 0
    for (const l of balances?.lines ?? []) {
      const v = Number(l.amount_in_default_currency)
      if (v > 0) owedToYou += v
      else youOwe -= v
    }
    return { owedToYou, youOwe }
  }, [balances])
  const currency = balances?.default_currency ?? group?.default_currency ?? 'BRL'

  const settle = useMutation({
    mutationFn: async () => {
      if (!group || !settling || !selfMember) throw new Error('no group')
      const amount = Number(settleAmount.replace(',', '.'))
      if (!(amount > 0)) throw new Error(t('people.settleInvalid', 'Informe um valor maior que zero'))
      const owesYou = Number(settling.line.amount) > 0
      return groupsApi.settlements.create(group.id, {
        from_member_id: owesYou ? settling.person.id : selfMember.id,
        to_member_id: owesYou ? selfMember.id : settling.person.id,
        amount,
        currency: settling.line.currency,
        date: localDateString(),
        // Marking a balance as received only clears it; no transaction.
        create_receiver_transaction: false,
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['people-balances'] })
      setSettling(null)
      toast.success(t('people.settled', 'Pagamento registrado'))
    },
    onError: (err: unknown) => toast.error(extractApiError(err, t('common.error'))),
  })

  const add = async () => {
    const name = newName.trim()
    if (!name) return
    try {
      await addPerson.mutateAsync(name)
      setNewName('')
    } catch (err) {
      toast.error(extractApiError(err, t('common.error')))
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <PageHeader section={t('nav.groupAnalysis')} title={t('nav.people')} />
        <SplitTabs />
      </div>

      {isLoading ? (
        <Skeleton className="h-32 w-full" />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-xl border border-border p-4">
              <div className="text-xs text-muted-foreground">{t('people.owedToYou', 'Te devem')}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums text-emerald-600">
                {formatCurrency(totals.owedToYou, currency, locale)}
              </div>
            </div>
            <div className="rounded-xl border border-border p-4">
              <div className="text-xs text-muted-foreground">{t('people.youOwe', 'Você deve')}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums">
                {formatCurrency(totals.youOwe, currency, locale)}
              </div>
            </div>
          </div>

          {canWrite && (
            <div className="flex max-w-md items-center gap-2">
              <Input
                placeholder={t('people.newPlaceholder', 'Nova pessoa')}
                value={newName}
                maxLength={100}
                onChange={(e) => setNewName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    void add()
                  }
                }}
              />
              <Button size="sm" disabled={!newName.trim() || addPerson.isPending} onClick={() => void add()}>
                <Plus size={14} className="me-1" />
                {t('people.add', 'Adicionar')}
              </Button>
            </div>
          )}

          {people.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              {t('people.empty', 'Ninguém ainda. Adicione uma pessoa aqui ou divida uma transação com ela.')}
            </p>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {people.map((person) => {
                const lines = linesOf(person.id)
                return (
                  <div key={person.id} className="rounded-xl border border-border p-4">
                    <div className="flex items-center justify-between gap-2">
                      <div className="font-medium">{person.name}</div>
                      {canWrite && lines.length === 0 && (
                        <button
                          type="button"
                          aria-label={t('people.delete', 'Apagar {{name}}', { name: person.name })}
                          className="text-muted-foreground hover:text-destructive"
                          onClick={() => setDeleting(person)}
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      )}
                    </div>
                    <label className="mt-2 flex items-center justify-between gap-2 text-xs text-muted-foreground">
                      <span>{t('people.paysOnDay')}</span>
                      <select
                        className="rounded-md border border-border bg-card px-2 py-1 text-sm text-foreground disabled:opacity-60"
                        value={person.pays_on_day ?? ''}
                        disabled={!canWrite || setPaysOnDay.isPending}
                        onChange={(e) =>
                          setPaysOnDay.mutate({ person, day: e.target.value === '' ? null : Number(e.target.value) })
                        }
                      >
                        <option value="">{t('people.paysOnDayNone')}</option>
                        {Array.from({ length: 31 }, (_, i) => i + 1).map((d) => (
                          <option key={d} value={d}>
                            {t('people.paysOnDayEvery', { day: d })}
                          </option>
                        ))}
                      </select>
                    </label>
                    {person.pays_on_day != null && (
                      <label className="mt-2 flex items-center justify-between gap-2 text-xs text-muted-foreground">
                        <span>{t('people.chargesUntil')}</span>
                        <select
                          className="rounded-md border border-border bg-card px-2 py-1 text-sm text-foreground disabled:opacity-60"
                          value={person.charges_until_day ?? ''}
                          disabled={!canWrite || setPaysOnDay.isPending}
                          onChange={(e) =>
                            setPaysOnDay.mutate({ person, until: e.target.value === '' ? null : Number(e.target.value) })
                          }
                        >
                          <option value="">{t('people.chargesUntilNone')}</option>
                          {Array.from({ length: 31 }, (_, i) => i + 1).map((d) => (
                            <option key={d} value={d}>
                              {t('people.paysOnDayEvery', { day: d })}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                    {person.pays_on_day != null && (
                      <p className="mt-1 text-[11px] text-muted-foreground">{t('people.chargesUntilHint')}</p>
                    )}
                    {lines.length === 0 ? (
                      <div className="mt-2 text-sm text-muted-foreground">{t('people.even', 'Quites')}</div>
                    ) : (
                      lines.map((line) => {
                        const owesYou = Number(line.amount) > 0
                        const value = Math.abs(Number(line.amount))
                        return (
                          <div key={line.currency} className="mt-2 flex items-center justify-between gap-2">
                            <div>
                              <span
                                className={
                                  owesYou
                                    ? 'text-lg font-semibold tabular-nums text-emerald-600'
                                    : 'text-lg font-semibold tabular-nums'
                                }
                              >
                                {formatCurrency(value, line.currency, locale)}
                              </span>{' '}
                              <span className="text-xs text-muted-foreground">
                                {owesYou ? t('people.owesYou', 'te deve') : t('people.youOweThem', 'você deve')}
                              </span>
                            </div>
                            {canWrite && (
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => {
                                  setSettling({ person, line })
                                  setSettleAmount(value.toFixed(2))
                                }}
                              >
                                {owesYou ? t('people.received', 'Recebi') : t('people.paid', 'Paguei')}
                              </Button>
                            )}
                          </div>
                        )
                      })
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </>
      )}

      <DeleteConfirmationDialog
        open={!!deleting}
        title={t('people.deleteTitle', 'Apagar pessoa')}
        description={t('people.deleteDescription', 'Apagar {{name}}? Só dá para apagar quem não está em nenhuma transação.', { name: deleting?.name })}
        isPending={remove.isPending}
        onClose={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />
      <Dialog open={!!settling} onOpenChange={(open) => !open && setSettling(null)}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>
              {settling && Number(settling.line.amount) > 0
                ? t('people.receivedFrom', 'Recebi de {{name}}', { name: settling?.person.name })
                : t('people.paidTo', 'Paguei para {{name}}', { name: settling?.person.name })}
            </DialogTitle>
          </DialogHeader>
          <Input
            type="number"
            inputMode="decimal"
            step="0.01"
            min="0"
            value={settleAmount}
            onChange={(e) => setSettleAmount(e.target.value)}
            aria-label={t('people.amount', 'Valor')}
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setSettling(null)}>
              {t('common.cancel')}
            </Button>
            <Button disabled={settle.isPending} onClick={() => settle.mutate()}>
              {t('people.register', 'Registrar')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
