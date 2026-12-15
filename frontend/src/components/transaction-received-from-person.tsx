import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { Plus, UserCheck } from 'lucide-react'
import { toast } from 'sonner'

import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePeople } from '@/hooks/use-people'
import { groups as groupsApi } from '@/lib/api'
import { formatAmountInput, formatCurrency, parseAmountInput } from '@/lib/format'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { TransactionSettleInput } from '@/components/transaction-splits-section'

interface Props {
  /** The credit's amount: what the person paid in the Pix. */
  amount: number
  currency: string
  onSettle: (next: TransactionSettleInput | null) => void
  onValidityChange?: (valid: boolean) => void
  /** What this credit already settles, when it is being edited. */
  settledBy?: { group_id: string; from_member_id: string; amount: number | string }[]
  onUseGroup: () => void
}

/**
 * An incoming Pix from someone you paid for. It records the same settlement
 * the group form does (the person pays you back, linked to this credit), with
 * the amount following the Pix, and shows what the person still owes after it.
 */
export function TransactionReceivedFromPerson({
  amount,
  currency,
  onSettle,
  onValidityChange,
  settledBy,
  onUseGroup,
}: Props) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { group, people, selfMember, addPerson, ensureGroup } = usePeople()
  const saved = settledBy?.find((s) => s.group_id === group?.id)
  const [memberId, setMemberId] = useState<string | null>(saved?.from_member_id ?? null)
  // Empty means "all of the Pix"; typing an amount breaks that link.
  const [typed, setTyped] = useState<string | null>(saved ? String(Number(saved.amount)) : null)
  const [picking, setPicking] = useState(false)
  const [newName, setNewName] = useState('')

  const { data: balances } = useQuery({
    queryKey: ['people-balances', group?.id],
    queryFn: () => groupsApi.balances(group!.id),
    enabled: !!group,
  })

  const paid = typed === null ? amount : (parseAmountInput(typed, locale) ?? 0)
  const tooMuch = paid > amount + 0.004
  const valid = memberId === null || (paid > 0 && !tooMuch)

  // What the person owed before this credit: the balance already counts the
  // settlement saved on it, so that part is added back when editing.
  const owedBefore = useMemo(() => {
    if (!memberId) return null
    const line = balances?.lines.find((l) => l.member_id === memberId && l.currency === currency)
    const now = line ? Number(line.amount) : 0
    return now + (saved && saved.from_member_id === memberId ? Number(saved.amount) : 0)
  }, [balances, memberId, currency, saved])

  const lastSent = useRef<string>('')
  useEffect(() => {
    onValidityChange?.(valid)
    const next: TransactionSettleInput | null =
      memberId && group && selfMember && valid
        ? { group_id: group.id, to_member_id: selfMember.id, payers: [{ member_id: memberId, amount: paid }] }
        : null
    const key = JSON.stringify(next)
    if (key === lastSent.current) return
    lastSent.current = key
    onSettle(next)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [memberId, group?.id, selfMember?.id, paid, valid])

  const nameOf = (id: string) => people.find((p) => p.id === id)?.name ?? ''

  const pick = (id: string) => {
    setMemberId(id)
    setPicking(false)
    setNewName('')
  }

  const createPerson = async () => {
    const name = newName.trim()
    if (!name) return
    try {
      await ensureGroup()
      const existing = people.find((p) => p.name.trim().toLowerCase() === name.toLowerCase())
      pick((existing ?? (await addPerson.mutateAsync(name))).id)
    } catch {
      toast.error(t('people.createFailed', 'Não foi possível adicionar a pessoa'))
    }
  }

  return (
    <div className="space-y-3 rounded-lg border border-border p-3">
      <div className="flex items-center gap-2 text-sm font-medium">
        <UserCheck className="h-4 w-4 text-muted-foreground" />
        {t('people.receivedTitle', 'Recebido de pessoa')}
      </div>

      <div className="space-y-1.5">
        <span className="text-xs text-muted-foreground">{t('people.receivedWho', 'Quem pagou')}</span>
        <div className="flex flex-wrap gap-2">
          {people.map((p) => (
            <Button
              key={p.id}
              type="button"
              size="sm"
              variant={memberId === p.id ? 'default' : 'outline'}
              onClick={() => setMemberId(memberId === p.id ? null : p.id)}
            >
              {p.name}
            </Button>
          ))}
          {!picking && (
            <Button type="button" size="sm" variant="ghost" onClick={() => setPicking(true)}>
              <Plus className="h-4 w-4 me-1" />
              {t('people.pick', 'Escolher ou adicionar pessoa')}
            </Button>
          )}
        </div>
        {picking && (
          <div className="flex items-center gap-2 rounded-md bg-muted/40 p-2">
            <Input
              className="h-8 text-sm"
              placeholder={t('people.newPlaceholder', 'Nova pessoa')}
              value={newName}
              maxLength={100}
              onChange={(e) => setNewName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  void createPerson()
                }
              }}
            />
            <Button type="button" size="sm" disabled={!newName.trim() || addPerson.isPending} onClick={() => void createPerson()}>
              {t('people.add', 'Adicionar')}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setPicking(false)}>
              {t('common.cancel', 'Cancelar')}
            </Button>
          </div>
        )}
      </div>

      {memberId && (
        <div className="space-y-1.5">
          <label className="text-xs text-muted-foreground" htmlFor="received-amount">
            {t('people.receivedAmount', 'Valor (acompanha o Pix)')}
          </label>
          <Input
            id="received-amount"
            inputMode="decimal"
            className="h-8 w-36 text-sm"
            value={typed ?? formatAmountInput(amount, locale)}
            onChange={(e) => setTyped(e.target.value)}
          />
          {tooMuch && (
            <p className="text-xs text-destructive">
              {t('people.receivedTooMuch', 'Mais do que o valor recebido ({{amount}})', {
                amount: formatCurrency(amount, currency, locale),
              })}
            </p>
          )}
          {owedBefore !== null && valid && (
            <p className={cn('text-xs tabular-nums text-muted-foreground')}>
              {t('people.receivedBalance', 'Saldo de {{name}}: {{before}} → {{after}}', {
                name: nameOf(memberId),
                before: formatCurrency(owedBefore, currency, locale),
                after: formatCurrency(owedBefore - paid, currency, locale),
              })}
            </p>
          )}
        </div>
      )}

      <button type="button" className="block text-xs text-primary hover:underline" onClick={onUseGroup}>
        {t('people.useGroup', 'Dividir em um grupo (viagem, evento)')}
      </button>
    </div>
  )
}
