import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Plus, Users, X } from 'lucide-react'
import { toast } from 'sonner'

import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePeople } from '@/hooks/use-people'
import { formatCurrency } from '@/lib/format'
import { buildQuickSplit, remainingPercent, rowsFromSplit, shareOf, type QuickSplitRow } from '@/lib/quick-split'
import { cn } from '@/lib/utils'
import type { TransactionSplitsInput } from '@/types'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { TransactionReceivedFromPerson } from '@/components/transaction-received-from-person'
import { TransactionSplitsSection, type TransactionSettleInput } from '@/components/transaction-splits-section'

interface Props {
  amount: number
  currency: string
  value: TransactionSplitsInput | null
  onChange: (next: TransactionSplitsInput | null) => void
  onValidityChange?: (valid: boolean) => void
  /** Offered for an incoming transaction: record it as people paying back. */
  onSettle?: (next: TransactionSettleInput | null) => void
  settledBy?: { group_id: string; from_member_id: string; amount: number | string }[]
  /** Credits are paybacks and a debit already shared in a group keeps the group form. */
  isDebit: boolean
}

const PRESETS = ['50', '100']

/**
 * Splits an expense with one or more people: pick them from your list or
 * add one on the spot, and give each a share (50%, all of it, or any
 * percentage). What is left stays with you. Paybacks and splits already
 * made inside a group keep the group form.
 */
export function TransactionPeopleSplit(props: Props) {
  const { value, isDebit } = props
  const { t } = useTranslation()
  const { group, isLoading } = usePeople()
  // Which form a debit shows is settled once, when the people are known, so a
  // person added mid-split (not yet in the cached group) cannot flip it.
  const [mode, setMode] = useState<'quick' | 'group' | null>(() =>
    value && value.share_type !== 'percent' ? 'group' : null,
  )
  if (mode === null && !isLoading) {
    const quick = !value || (
      value.share_type === 'percent' &&
      group !== null &&
      value.splits.every((s) => group.members.some((m) => m.id === s.group_member_id))
    )
    setMode(quick ? 'quick' : 'group')
  }

  // An incoming transaction is recorded as a payback: by default from one
  // person of the list, or through the group form for anything else.
  const [creditGroup, setCreditGroup] = useState<boolean | null>(null)
  if (!isDebit && creditGroup === null && !isLoading) {
    const people = group?.id
    const others = (props.settledBy ?? []).some((s) => s.group_id !== people) ||
      new Set((props.settledBy ?? []).map((s) => s.from_member_id)).size > 1
    setCreditGroup(!props.onSettle || !!value || others)
  }
  if (!isDebit && creditGroup === null) return null
  if (!isDebit && creditGroup === false && props.onSettle) {
    return (
      <TransactionReceivedFromPerson
        amount={props.amount}
        currency={props.currency}
        onSettle={props.onSettle}
        onValidityChange={props.onValidityChange}
        settledBy={props.settledBy}
        onUseGroup={() => {
          props.onSettle?.(null)
          props.onValidityChange?.(true)
          setCreditGroup(true)
        }}
      />
    )
  }

  if (isDebit && mode === null) return null

  if (!isDebit || mode === 'group') {
    return (
      <div className="space-y-2">
        <TransactionSplitsSection {...props} />
        {!isDebit && props.onSettle && (
          <button
            type="button"
            className="text-xs text-primary hover:underline"
            onClick={() => {
              props.onChange(null)
              props.onSettle?.(null)
              setCreditGroup(false)
            }}
          >
            {t('people.backToReceived', 'Voltar para recebido de pessoa')}
          </button>
        )}
        {isDebit && (
          <button
            type="button"
            className="text-xs text-primary hover:underline"
            onClick={() => {
              props.onChange(null)
              setMode('quick')
            }}
          >
            {t('people.backToQuick', 'Voltar para dividir com pessoas')}
          </button>
        )}
      </div>
    )
  }
  return <QuickSplit {...props} onUseGroup={() => {
    props.onChange(null)
    setMode('group')
  }} />
}

function QuickSplit({
  amount,
  currency,
  value,
  onChange,
  onValidityChange,
  onUseGroup,
}: Props & { onUseGroup: () => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { people, selfMember, addPerson, ensureGroup, group } = usePeople()
  const [rows, setRows] = useState<QuickSplitRow[]>([])
  const [custom, setCustom] = useState<Set<string>>(new Set())
  const [picking, setPicking] = useState(false)
  const [newName, setNewName] = useState('')
  const hydrated = useRef(false)

  // Reopen what was saved once the people are known.
  useEffect(() => {
    if (hydrated.current) return
    if (value && !group) return
    const seeded = rowsFromSplit(value, selfMember?.id ?? null)
    setRows(seeded)
    setCustom(new Set(seeded.filter((r) => !PRESETS.includes(r.percent)).map((r) => r.memberId)))
    hydrated.current = true
  }, [value, group, selfMember])

  const result = buildQuickSplit(rows, selfMember?.id ?? null)

  useEffect(() => {
    if (!hydrated.current) return
    onChange(result.value)
    onValidityChange?.(result.valid)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, selfMember?.id])

  const nameOf = (id: string) => people.find((p) => p.id === id)?.name ?? ''
  const free = remainingPercent(rows)
  const available = people.filter((p) => !rows.some((r) => r.memberId === p.id))

  const setPercent = (memberId: string, percent: string) =>
    setRows((prev) => prev.map((r) => (r.memberId === memberId ? { ...r, percent } : r)))

  const addRow = (memberId: string) => {
    // Half by default, or whatever is left when less than half is free.
    setRows((prev) => [...prev, { memberId, percent: String(Math.min(50, remainingPercent(prev))) }])
    setPicking(false)
    setNewName('')
  }

  const createPerson = async () => {
    const name = newName.trim()
    if (!name) return
    try {
      // The group also needs your own member for a share you keep.
      await ensureGroup()
      // Typing a name you already have picks that person.
      const existing = people.find((p) => p.name.trim().toLowerCase() === name.toLowerCase())
      const person = existing ?? await addPerson.mutateAsync(name)
      if (rows.some((r) => r.memberId === person.id)) {
        setPicking(false)
        setNewName('')
        return
      }
      addRow(person.id)
    } catch {
      toast.error(t('people.createFailed', 'Não foi possível adicionar a pessoa'))
    }
  }

  return (
    <div className="space-y-3 rounded-lg border border-border p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-medium">
          <Users className="h-4 w-4 text-muted-foreground" />
          {t('people.splitTitle', 'Dividir com pessoas')}
        </div>
        {rows.length > 0 && (
          <span className={cn('text-xs tabular-nums', result.valid ? 'text-muted-foreground' : 'text-destructive')}>
            {result.valid
              ? t('people.yourShare', 'Sua parte: {{percent}}% ({{amount}})', {
                  percent: result.selfPercent,
                  amount: formatCurrency(shareOf(amount, String(result.selfPercent)), currency, locale),
                })
              : t('people.invalid', 'Confira as porcentagens: no máximo 100%')}
          </span>
        )}
      </div>

      {rows.map((row) => {
        const isCustom = custom.has(row.memberId) || !PRESETS.includes(row.percent)
        const name = nameOf(row.memberId)
        // What this row can take: what nobody else holds.
        const room = remainingPercent(rows, row.memberId)
        return (
          <div key={row.memberId} className="space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-medium truncate">{name}</span>
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted-foreground tabular-nums">
                  {formatCurrency(shareOf(amount, row.percent), currency, locale)}
                </span>
                <button
                  type="button"
                  aria-label={t('people.remove', 'Remover {{name}}', { name })}
                  className="text-muted-foreground hover:text-foreground"
                  onClick={() => setRows((prev) => prev.filter((r) => r.memberId !== row.memberId))}
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <Button
                type="button"
                size="sm"
                variant={!isCustom && row.percent === '50' ? 'default' : 'outline'}
                disabled={room < 50}
                onClick={() => {
                  setCustom((s) => new Set([...s].filter((id) => id !== row.memberId)))
                  setPercent(row.memberId, '50')
                }}
              >
                50%
              </Button>
              <Button
                type="button"
                size="sm"
                variant={!isCustom && row.percent === '100' ? 'default' : 'outline'}
                disabled={room < 100}
                onClick={() => {
                  setCustom((s) => new Set([...s].filter((id) => id !== row.memberId)))
                  setPercent(row.memberId, '100')
                }}
              >
                {t('people.allOf', '100% {{name}}', { name })}
              </Button>
              <Button
                type="button"
                size="sm"
                variant={isCustom ? 'default' : 'outline'}
                onClick={() => {
                  setCustom((s) => new Set(s).add(row.memberId))
                  if (PRESETS.includes(row.percent)) setPercent(row.memberId, '')
                }}
              >
                {t('people.other', 'Outra')}
              </Button>
            </div>
            {isCustom && (
              <div className="flex items-center gap-1">
                <Input
                  type="number"
                  inputMode="decimal"
                  step="0.01"
                  min="0"
                  max={room}
                  className="w-24 h-8 text-sm"
                  aria-label={t('people.percentOf', 'Porcentagem de {{name}}', { name })}
                  value={row.percent}
                  onChange={(e) => {
                    // Typing past what is free stops at what is free.
                    const typed = Number(e.target.value.replace(',', '.'))
                    setPercent(row.memberId, Number.isFinite(typed) && typed > room ? String(room) : e.target.value)
                  }}
                  autoFocus
                />
                <span className="text-xs text-muted-foreground">%</span>
              </div>
            )}
          </div>
        )
      })}

      {picking ? (
        <div className="space-y-2 rounded-md bg-muted/40 p-2">
          {available.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {available.map((p) => (
                <Button key={p.id} type="button" size="sm" variant="outline" onClick={() => addRow(p.id)}>
                  {p.name}
                </Button>
              ))}
            </div>
          )}
          <div className="flex items-center gap-2">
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
            <Button
              type="button"
              size="sm"
              disabled={!newName.trim() || addPerson.isPending}
              onClick={() => void createPerson()}
            >
              {t('people.add', 'Adicionar')}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setPicking(false)}>
              {t('common.cancel', 'Cancelar')}
            </Button>
          </div>
        </div>
      ) : (
        <Button type="button" size="sm" variant="outline" disabled={free <= 0} onClick={() => setPicking(true)}>
          <Plus className="h-4 w-4 me-1" />
          {rows.length === 0
            ? t('people.pick', 'Escolher ou adicionar pessoa')
            : t('people.addAnother', 'Adicionar outra pessoa')}
        </Button>
      )}

      <button type="button" className="block text-xs text-primary hover:underline" onClick={onUseGroup}>
        {t('people.useGroup', 'Dividir em um grupo (viagem, evento)')}
      </button>
    </div>
  )
}
