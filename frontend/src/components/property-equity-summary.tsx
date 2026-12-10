import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Landmark, Loader2, Pencil } from 'lucide-react'
import { toast } from 'sonner'

import { accounts as accountsApi } from '@/lib/api'
import { localDateString } from '@/lib/date-utils'
import { formatCurrency } from '@/lib/format'
import { getLoanDebtPrimary, getPropertyEquity } from '@/lib/property-equity'
import { Button } from '@/components/ui/button'
import { DatePickerInput } from '@/components/ui/date-picker-input'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Hint } from '@/components/ui/tooltip'
import type { Account, Asset } from '@/types'

/**
 * The loans secured against a property, with its value, debt and equity.
 * Renders nothing for a property without a linked loan, unless the person
 * can write: then it offers to enter the amount still owed, which creates the
 * loan linked to the property. When the property has no value in the display
 * currency (no FX rate), the loans are still listed and only the equity line
 * is left out.
 */
export function PropertyEquitySummary({
  asset,
  loans,
  currency,
  locale,
  mask,
  canWrite = false,
}: {
  asset: Asset
  loans: Account[]
  currency: string
  locale: string
  mask: (value: string) => string
  canWrite?: boolean
}) {
  const { t } = useTranslation()
  // `null` enters a new loan; an account updates what that loan still owes.
  const [editing, setEditing] = useState<Account | null | undefined>(undefined)
  const linked = loans.filter(loan => loan.type === 'loan' && loan.secured_asset_id === asset.id)
  const equity = getPropertyEquity(asset, linked, currency)
  if (linked.length === 0 && !canWrite) return null

  return (
    <div className="px-4 py-3 border-t border-border bg-muted/20 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-xs font-semibold">{t('assets.linkedLoans')}</h3>
        {canWrite && linked.length === 0 && (
          <Button size="sm" variant="outline" className="h-7 px-2.5 text-xs" onClick={() => setEditing(null)}>
            <Landmark size={13} className="me-1" aria-hidden="true" />
            {t('assets.loanBalance.enter')}
          </Button>
        )}
      </div>
      {linked.length === 0 ? (
        <p className="text-xs text-muted-foreground">{t('assets.loanBalance.none')}</p>
      ) : (
        <div className="space-y-1">
          {linked.map(loan => (
            <div key={loan.id} className="flex items-center justify-between gap-3 text-xs">
              <Link to={`/accounts/${loan.id}`} className="text-muted-foreground hover:underline truncate">
                {loan.display_name || loan.name}
              </Link>
              <span className="flex items-center gap-1.5 shrink-0">
                <span className="tabular-nums">
                  {mask(formatCurrency(getLoanDebtPrimary(loan), currency, locale))}
                </span>
                {canWrite && !loan.connection_id && (
                  <Hint label={t('assets.loanBalance.update')}>
                    <button
                      type="button"
                      aria-label={t('assets.loanBalance.update')}
                      className="p-1 rounded text-muted-foreground/60 hover:text-foreground transition-colors"
                      onClick={() => setEditing(loan)}
                    >
                      <Pencil size={12} />
                    </button>
                  </Hint>
                )}
              </span>
            </div>
          ))}
        </div>
      )}
      {linked.length > 0 && equity && (
        <p className="pt-2 border-t border-border text-xs font-medium">
          {t('assets.propertyEquity', {
            value: mask(formatCurrency(equity.value, currency, locale)),
            debt: mask(formatCurrency(equity.debt, currency, locale)),
            equity: mask(formatCurrency(equity.equity, currency, locale)),
          })}
        </p>
      )}
      {editing !== undefined && (
        <LoanBalanceDialog asset={asset} loan={editing} onClose={() => setEditing(undefined)} />
      )}
    </div>
  )
}

/**
 * What the loan still owes on a date. On a new loan it creates the loan,
 * linked to the property; on one already linked it moves its opening balance,
 * so the installments paid after that date keep lowering it.
 */
function LoanBalanceDialog({
  asset,
  loan,
  onClose,
}: {
  asset: Asset
  loan: Account | null
  onClose: () => void
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [name, setName] = useState(t('assets.loanBalance.defaultName', { name: asset.name }))
  const [amount, setAmount] = useState(
    loan ? String(Math.max(0, -Number(loan.current_balance))) : '',
  )
  const [date, setDate] = useState(localDateString())

  const mutation = useMutation({
    mutationFn: async () => {
      const balance = parseFloat(amount)
      if (loan) {
        return accountsApi.update(loan.id, { balance, balance_date: date })
      }
      return accountsApi.create({
        name: name.trim() || t('assets.loanBalance.defaultName', { name: asset.name }),
        type: 'loan',
        balance,
        balance_date: date,
        currency: asset.currency,
        secured_asset_id: asset.id,
      })
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['accounts'] })
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
      void queryClient.invalidateQueries({ queryKey: ['reports'] })
      toast.success(t('assets.loanBalance.saved'))
      onClose()
    },
    onError: (e) => {
      const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
      toast.error(typeof detail === 'string' ? detail : t('common.error'))
    },
  })

  const valid = amount !== '' && Number.isFinite(parseFloat(amount)) && parseFloat(amount) >= 0 && !!date

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{loan ? t('assets.loanBalance.update') : t('assets.loanBalance.enter')}</DialogTitle>
          <DialogDescription>{t('assets.loanBalance.description')}</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          {!loan && (
            <div className="space-y-2">
              <Label htmlFor="loan-balance-name">{t('assets.loanBalance.name')}</Label>
              <Input id="loan-balance-name" value={name} onChange={e => setName(e.target.value)} />
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-2">
              <Label htmlFor="loan-balance-amount">{t('assets.loanBalance.amount')}</Label>
              <Input
                id="loan-balance-amount"
                type="number"
                step="0.01"
                min="0"
                value={amount}
                onChange={e => setAmount(e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label>{t('assets.loanBalance.date')}</Label>
              <DatePickerInput value={date} onChange={setDate} />
            </div>
          </div>
          {!loan && (
            <p className="text-xs text-muted-foreground">{t('assets.loanBalance.termsHint')}</p>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button disabled={!valid || mutation.isPending} onClick={() => mutation.mutate()}>
            {mutation.isPending && <Loader2 size={14} className="me-1 animate-spin" />}
            {t('common.save')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
