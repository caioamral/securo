import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { PiggyBank } from 'lucide-react'

import { getAccountName } from '@/lib/account-utils'
import { formatCurrency } from '@/lib/format'
import type { Account } from '@/types'

interface ReserveRow {
  id: string
  name: string | null
  currency: string
  amount: number
  account: Account
}

/** The reserves (cofrinhos) of the open accounts that hold money, largest first. */
function reserveRows(accounts: Account[]): ReserveRow[] {
  return accounts
    .filter((acc) => !acc.is_closed)
    .flatMap((acc) =>
      (acc.reserved_balances ?? [])
        .filter((reserve) => Number(reserve.amount) > 0)
        .map((reserve) => ({
          id: reserve.id,
          name: reserve.name,
          currency: reserve.currency,
          amount: Number(reserve.amount),
          account: acc,
        })),
    )
    .sort((a, b) => b.amount - a.amount)
}

/** One subtotal per currency: no reserve FX conversion is invented (ADR 0022). */
function totalsByCurrency(rows: ReserveRow[]): [string, number][] {
  const totals = new Map<string, number>()
  for (const row of rows) totals.set(row.currency, (totals.get(row.currency) ?? 0) + row.amount)
  return [...totals.entries()]
}

/**
 * The reserves of every account, listed apart on the Accounts page.
 *
 * They are kept by the bank beside the account balance and never added to it
 * (ADR 0022); each one is an asset, so it counts in net worth (ADR 0151).
 */
export function AccountReservesCard({
  accounts,
  mask,
  locale,
}: {
  accounts: Account[]
  mask: (value: string) => string
  locale: string
}) {
  const { t } = useTranslation()
  const rows = reserveRows(accounts)
  if (rows.length === 0) return null
  const totals = totalsByCurrency(rows)

  return (
    <section
      aria-labelledby="account-reserves-title"
      className="bg-card rounded-xl border border-border shadow-sm"
    >
      <div className="flex items-start justify-between gap-3 px-5 py-3.5 border-b border-border">
        <div className="min-w-0">
          <h2 id="account-reserves-title" className="text-sm font-medium text-muted-foreground">
            {t('accounts.reservesTitle')}
          </h2>
          <p className="text-xs text-muted-foreground">{t('accounts.reservesHint')}</p>
        </div>
        <div className="shrink-0 text-end" data-testid="account-reserves-total">
          {totals.map(([currency, amount]) => (
            <p key={currency} className="text-sm font-semibold tabular-nums text-foreground">
              {mask(formatCurrency(amount, currency, locale))}
            </p>
          ))}
        </div>
      </div>
      <ul className="divide-y divide-muted">
        {rows.map((row) => (
          <li key={row.id}>
            <Link
              to={`/accounts/${row.account.id}`}
              className="flex items-center gap-3 px-5 py-3 hover:bg-muted/50 transition-colors"
            >
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground">
                <PiggyBank size={16} aria-hidden="true" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-foreground truncate">
                  {row.name || t('accounts.reservedBalanceFallback')}
                </p>
                <p className="text-xs text-muted-foreground truncate">{getAccountName(row.account)}</p>
              </div>
              <p className="shrink-0 text-xs sm:text-sm font-semibold tabular-nums text-foreground">
                {mask(formatCurrency(row.amount, row.currency, locale))}
              </p>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  )
}
