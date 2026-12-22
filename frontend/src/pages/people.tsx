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
import { PeopleBreakdownPanel } from '@/components/people-breakdown'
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
  // `all` is set when a person has several currencies: the balance is shown as one
  // net amount and settling it clears every currency line.
  const [settling, setSettling] = useState<
    { person: GroupMember; line: GroupBalanceLine; all?: GroupBalanceLine[] } | null
  >(null)
  const [settleAmount, setSettleAmount] = useState('')
  const [deleting, setDeleting] = useState<GroupMember | null>(null)
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const toggle = (id: string) =>
    setExpanded((prev) => {
      const next = new Set(prev)
      if (!next.delete(id)) next.add(id)
      return next
    })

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
    mutationFn: ({ person, ...fields }: { person: GroupMember; day?: number | null; until?: number | null; byBill?: boolean }) =>
      groupsApi.members.update(group!.id, person.id, {
        ...('day' in fields ? { pays_on_day: fields.day } : {}),
        ...('until' in fields ? { charges_until_day: fields.until } : {}),
        ...('byBill' in fields ? { charges_by_card_bill: fields.byBill } : {}),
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

  // The balance with a person as one number in the group's currency: what they
  // owe you less what you owe them, across currencies.
  const netOf = (memberId: string) =>
    linesOf(memberId).reduce((sum, l) => sum + Number(l.amount_in_default_currency), 0)

  // Money owed to you, and money you owe, each in the group's currency, one net
  // balance per person so a person owing in one currency and owed in another
  // is not counted on both sides.
  const totals = useMemo(() => {
    const byPerson = new Map<string, number>()
    for (const l of balances?.lines ?? []) {
      byPerson.set(l.member_id, (byPerson.get(l.member_id) ?? 0) + Number(l.amount_in_default_currency))
    }
    let owedToYou = 0
    let youOwe = 0
    for (const v of byPerson.values()) {
      if (v > 0) owedToYou += v
      else youOwe -= v
    }
    return { owedToYou, youOwe }
  }, [balances])
  const currency = balances?.default_currency ?? group?.default_currency ?? 'BRL'

  const settle = useMutation({
    mutationFn: async () => {
      if (!group || !settling || !selfMember) throw new Error('no group')
      const clear = (line: GroupBalanceLine, amount: number) => {
        const owesYou = Number(line.amount) > 0
        return groupsApi.settlements.create(group.id, {
          from_member_id: owesYou ? settling.person.id : selfMember.id,
          to_member_id: owesYou ? selfMember.id : settling.person.id,
          amount,
          currency: line.currency,
          date: localDateString(),
          // Marking a balance as received only clears it; no transaction.
          create_receiver_transaction: false,
        })
      }
      // A net balance across currencies clears each currency line in full.
      if (settling.all) {
        for (const line of settling.all) await clear(line, Math.abs(Number(line.amount)))
        return
      }
      const amount = Number(settleAmount.replace(',', '.'))
      if (!(amount > 0)) throw new Error(t('people.settleInvalid', 'Informe um valor maior que zero'))
      return clear(settling.line, amount)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['people-balances'] })
      setSettling(null)
      toast.success(t('people.settled', 'Pagamento registrado'))
    },
    onError: (err: unknown) => {
      // A partial run leaves some currencies cleared: show what is left.
      queryClient.invalidateQueries({ queryKey: ['people-balances'] })
      toast.error(extractApiError(err, t('common.error')))
    },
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
                // Several currencies are shown as one net amount in the group's currency.
                const net = netOf(person.id)
                const shown: GroupBalanceLine[] =
                  lines.length > 1
                    ? [{ member_id: person.id, currency, amount: net, amount_in_default_currency: net }]
                    : lines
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
                          value={person.charges_by_card_bill ? 'bill' : (person.charges_until_day ?? '')}
                          disabled={!canWrite || setPaysOnDay.isPending}
                          onChange={(e) => {
                            const value = e.target.value
                            // The two cutoffs exclude each other; the server clears the one not chosen.
                            if (value === 'bill') setPaysOnDay.mutate({ person, byBill: true })
                            else if (value !== '') setPaysOnDay.mutate({ person, until: Number(value) })
                            else setPaysOnDay.mutate({ person, until: null, byBill: false })
                          }}
                        >
                          <option value="">{t('people.chargesUntilNone')}</option>
                          <option value="bill">{t('people.chargesByBill')}</option>
                          {Array.from({ length: 31 }, (_, i) => i + 1).map((d) => (
                            <option key={d} value={d}>
                              {t('people.paysOnDayEvery', { day: d })}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                    {person.pays_on_day != null && (
                      <p className="mt-1 text-[11px] text-muted-foreground">{t(person.charges_by_card_bill ? 'people.chargesByBillHint' : 'people.chargesUntilHint')}</p>
                    )}
                    {lines.length === 0 ? (
                      <div className="mt-2 text-sm text-muted-foreground">{t('people.even', 'Quites')}</div>
                    ) : (
                      shown.map((line) => {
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
                                  setSettling({ person, line, all: lines.length > 1 ? lines : undefined })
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
                    <button
                      type="button"
                      className="mt-2 text-xs text-primary hover:underline"
                      aria-expanded={expanded.has(person.id)}
                      onClick={() => toggle(person.id)}
                    >
                      {expanded.has(person.id) ? t('people.breakdown_hideDetails') : t('people.breakdown_details')}
                    </button>
                    {expanded.has(person.id) && <PeopleBreakdownPanel memberId={person.id} />}
                    {lines.length > 1 && (
                      <p className="mt-1 text-[11px] tabular-nums text-muted-foreground">
                        {lines
                          .map((l) => formatCurrency(Number(l.amount), l.currency, locale))
                          .join(' · ')}
                      </p>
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
            // A net balance across currencies is settled in full.
            disabled={!!settling?.all}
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
