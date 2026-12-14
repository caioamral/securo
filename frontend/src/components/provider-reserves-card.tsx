import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { Switch } from '@/components/ui/switch'
import { accounts as accountsApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { formatCurrency } from '@/lib/format'
import { invalidateFinancialQueries } from '@/lib/invalidate-queries'
import type { Account } from '@/types'

interface Props {
  accounts: Account[]
  canWrite: boolean
  locale: string
  mask: (value: string) => string
}

/** The funds a bank keeps reserved inside an account (Mercado Pago cofrinhos),
 * listed beside the holdings so they are not missed (ADR 0150). They are not
 * assets: the switch is the one of ADR 0146 and only decides whether the
 * reserve counts in net worth. */
export function ProviderReservesCard({ accounts, canWrite, locale, mask }: Props) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const mutation = useMutation({
    mutationFn: ({ accountId, reservedId, counts }: { accountId: string; reservedId: string; counts: boolean }) =>
      accountsApi.setReservedCountsInNetWorth(accountId, reservedId, counts),
    onSuccess: () => invalidateFinancialQueries(queryClient),
    onError: (error) => toast.error(extractApiError(error)),
  })

  const withReserves = accounts.filter(
    (account) => !account.is_closed && (account.reserved_balances?.length ?? 0) > 0,
  )
  if (withReserves.length === 0) return null

  return (
    <section
      data-testid="provider-reserves"
      className="rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5"
    >
      <p className="text-sm font-semibold text-foreground">{t('accounts.reservedBalances')}</p>
      <p className="mb-3 text-[10px] text-muted-foreground sm:text-xs">{t('assets.reservesHint')}</p>
      <div className="space-y-4">
        {withReserves.map((account) => (
          <div key={account.id}>
            <Link
              to={`/accounts/${account.id}`}
              className="text-xs font-medium text-muted-foreground hover:text-foreground"
            >
              {account.display_name || account.name}
            </Link>
            <ul className="mt-1 space-y-2">
              {account.reserved_balances!.map((reserved) => {
                const name = reserved.name || t('accounts.reservedBalanceFallback')
                return (
                  <li key={reserved.id} className="flex items-center justify-between gap-3 text-sm">
                    <span className="truncate text-foreground">{name}</span>
                    <span className="shrink-0 tabular-nums text-foreground">
                      {mask(formatCurrency(Number(reserved.amount), reserved.currency, locale))}
                    </span>
                    {canWrite && (
                      <label className="flex shrink-0 items-center gap-2 text-xs text-muted-foreground">
                        <Switch
                          checked={!!reserved.counts_in_net_worth}
                          disabled={mutation.isPending}
                          onCheckedChange={(checked) =>
                            mutation.mutate({ accountId: account.id, reservedId: reserved.id, counts: checked })
                          }
                          aria-label={t('accounts.reservedCountsInNetWorth', { name })}
                        />
                        <span className="hidden sm:inline">{t('accounts.reservedCountsShort')}</span>
                      </label>
                    )}
                  </li>
                )
              })}
            </ul>
          </div>
        ))}
      </div>
    </section>
  )
}
