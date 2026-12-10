import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link2, Loader2, Search, Unlink } from 'lucide-react'
import { toast } from 'sonner'

import { assets, transactions as transactionsApi } from '@/lib/api'
import { takesContributions } from '@/lib/asset-contributions'
import { formatCurrency } from '@/lib/format'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Hint } from '@/components/ui/tooltip'
import type { Asset, Transaction } from '@/types'

function apiErrorDetail(error: unknown): string | null {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' && detail.trim() ? detail : null
}

/** Everything a changed link moves: the asset, its history, and the totals
 *  the linked rows left (ADR 0090). */
function refreshAfterLink(queryClient: ReturnType<typeof useQueryClient>, assetId: string) {
  for (const key of [
    ['asset-contributions', assetId],
    ['assets'],
    ['asset-values', assetId],
    ['asset-trend', assetId],
    ['portfolio-trend'],
    ['transactions'],
    ['dashboard'],
    ['reports'],
    ['budgets'],
  ]) {
    void queryClient.invalidateQueries({ queryKey: key })
  }
}

/**
 * The transactions linked to an asset paid in parts: a consortium's
 * installments, the payments to a builder, a fund's capital calls (ADR 0090).
 * They stay in their accounts, leave income and expense, and add up here.
 */
export function AssetContributionsSection({
  asset,
  canWrite,
  locale,
  dateLocale,
  mask,
}: {
  asset: Asset
  canWrite: boolean
  locale: string
  dateLocale: string
  mask: (value: string) => string
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [linking, setLinking] = useState(false)

  const { data, isLoading } = useQuery({
    queryKey: ['asset-contributions', asset.id],
    queryFn: () => assets.contributions(asset.id),
  })

  const unlinkMutation = useMutation({
    mutationFn: (transactionId: string) => assets.unlinkContribution(asset.id, transactionId),
    onSuccess: () => {
      refreshAfterLink(queryClient, asset.id)
      toast.success(t('assets.contributions.unlinked'))
    },
    onError: (e) => toast.error(apiErrorDetail(e) ?? t('common.error')),
  })

  const money = (value: number) => mask(formatCurrency(value, asset.currency, locale))

  return (
    <div data-testid="asset-contributions" className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] font-semibold text-muted-foreground uppercase tracking-wider">
          {t('assets.contributions.title')}
        </p>
        {canWrite && (
          <Button size="sm" variant="outline" className="h-7 px-2.5 text-xs" onClick={() => setLinking(true)}>
            <Link2 size={13} className="me-1" aria-hidden="true" />
            {t('assets.contributions.link')}
          </Button>
        )}
      </div>

      {isLoading ? (
        <Skeleton className="h-16 w-full rounded-lg" />
      ) : !data || data.items.length === 0 ? (
        <p className="text-xs text-muted-foreground py-2">{t('assets.contributions.empty')}</p>
      ) : (
        <>
          <dl className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            {data.opening_amount != null && (
              <div className="rounded-lg border border-border px-3 py-2">
                <dt className="text-muted-foreground">{t('assets.contributions.opening')}</dt>
                <dd className="font-semibold tabular-nums">{money(data.opening_amount)}</dd>
              </div>
            )}
            <div className="rounded-lg border border-border px-3 py-2">
              <dt className="text-muted-foreground">{t('assets.contributions.paidIn')}</dt>
              <dd className="font-semibold tabular-nums">{money(data.paid_in)}</dd>
            </div>
            {data.paid_back > 0 && (
              <div className="rounded-lg border border-border px-3 py-2">
                <dt className="text-muted-foreground">{t('assets.contributions.paidBack')}</dt>
                <dd className="font-semibold tabular-nums">{money(data.paid_back)}</dd>
              </div>
            )}
            <div className="rounded-lg border border-primary/30 bg-primary/5 px-3 py-2">
              <dt className="text-muted-foreground">{t('assets.contributions.total')}</dt>
              <dd className="font-semibold tabular-nums">{money(data.total)}</dd>
            </div>
          </dl>
          <ul className="rounded-lg border border-border overflow-hidden divide-y divide-border">
            {data.items.map((item) => (
              <li key={item.transaction_id} data-testid="asset-contribution-row" className="flex items-center justify-between gap-3 py-2 px-3 text-sm">
                <div className="min-w-0">
                  <p className="truncate">{item.description}</p>
                  <p className="text-[11px] text-muted-foreground tabular-nums">
                    {new Date(item.date + 'T00:00:00').toLocaleDateString(dateLocale)}
                    {item.asset_amount < 0 && ` · ${t('assets.contributions.moneyBack')}`}
                  </p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <span className={`tabular-nums font-medium ${item.asset_amount < 0 ? 'text-rose-500' : ''}`} dir="ltr">
                    {item.asset_amount < 0 ? '−' : ''}{money(Math.abs(item.asset_amount))}
                  </span>
                  {canWrite && (
                    <Hint label={t('assets.contributions.unlink')}>
                      <button
                        type="button"
                        aria-label={t('assets.contributions.unlink')}
                        className="p-1 rounded text-muted-foreground/60 hover:text-rose-600 transition-colors"
                        disabled={unlinkMutation.isPending}
                        onClick={() => unlinkMutation.mutate(item.transaction_id)}
                      >
                        <Unlink size={13} />
                      </button>
                    </Hint>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </>
      )}

      {linking && (
        <LinkContributionsDialog
          asset={asset}
          linkedIds={new Set(data?.items.map((item) => item.transaction_id) ?? [])}
          locale={locale}
          dateLocale={dateLocale}
          mask={mask}
          onClose={() => setLinking(false)}
        />
      )}
    </div>
  )
}

/** Pick the account transactions that paid into the asset. */
function LinkContributionsDialog({
  asset,
  linkedIds,
  locale,
  dateLocale,
  mask,
  onClose,
}: {
  asset: Asset
  linkedIds: Set<string>
  locale: string
  dateLocale: string
  mask: (value: string) => string
  onClose: () => void
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<Set<string>>(new Set())

  const { data, isFetching } = useQuery({
    queryKey: ['transactions', 'asset-link-candidates', search],
    queryFn: () =>
      transactionsApi.list({
        q: search || undefined,
        limit: 50,
        exclude_transfers: true,
        sort_by: 'date',
        sort_dir: 'desc',
      }),
  })
  const candidates = useMemo(
    () => (data?.items ?? []).filter((tx: Transaction) => !linkedIds.has(tx.id)),
    [data, linkedIds],
  )

  const linkMutation = useMutation({
    mutationFn: () => assets.linkContributions(asset.id, [...selected]),
    onSuccess: () => {
      refreshAfterLink(queryClient, asset.id)
      toast.success(t('assets.contributions.linked'))
      onClose()
    },
    onError: (e) => toast.error(apiErrorDetail(e) ?? t('common.error')),
  })

  function toggle(id: string) {
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t('assets.contributions.linkTitle', { name: asset.name })}</DialogTitle>
          <DialogDescription>{t('assets.contributions.linkDescription')}</DialogDescription>
        </DialogHeader>
        <form
          className="relative"
          onSubmit={(e) => {
            e.preventDefault()
            setSearch(query.trim())
          }}
        >
          <Search size={14} className="absolute start-3 top-1/2 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onBlur={() => setSearch(query.trim())}
            placeholder={t('assets.contributions.searchPlaceholder')}
            aria-label={t('assets.contributions.searchPlaceholder')}
            className="ps-8"
          />
        </form>
        <div className="max-h-80 overflow-y-auto rounded-lg border border-border divide-y divide-border">
          {isFetching && candidates.length === 0 ? (
            <div className="flex justify-center py-6"><Loader2 size={16} className="animate-spin text-muted-foreground" /></div>
          ) : candidates.length === 0 ? (
            <p className="text-xs text-muted-foreground py-6 text-center">{t('assets.contributions.noCandidates')}</p>
          ) : (
            candidates.map((tx: Transaction) => (
              <label key={tx.id} className="flex items-center gap-3 px-3 py-2 text-sm cursor-pointer hover:bg-muted/40">
                <input
                  type="checkbox"
                  checked={selected.has(tx.id)}
                  onChange={() => toggle(tx.id)}
                  className="accent-primary"
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{tx.description}</span>
                  <span className="block text-[11px] text-muted-foreground tabular-nums">
                    {new Date(tx.date + 'T00:00:00').toLocaleDateString(dateLocale)}
                  </span>
                </span>
                <span className={`tabular-nums shrink-0 ${tx.type === 'credit' ? 'text-emerald-600' : ''}`} dir="ltr">
                  {tx.type === 'credit' ? '+' : '−'}{mask(formatCurrency(Number(tx.amount), tx.currency, locale))}
                </span>
              </label>
            ))
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button disabled={selected.size === 0 || linkMutation.isPending} onClick={() => linkMutation.mutate()}>
            {linkMutation.isPending && <Loader2 size={14} className="me-1 animate-spin" />}
            {t('assets.contributions.linkSelected', { n: selected.size })}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/**
 * In a saved transaction: the asset it pays into, or money back from. The
 * link is saved at once, apart from the transaction's own form.
 */
export function TransactionAssetLink({ transaction }: { transaction: Transaction }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [linked, setLinked] = useState<string>(transaction.asset_id ?? '')
  // Closed until asked for, so opening a transaction does not load the
  // assets; a row already linked opens on its own.
  const [expanded, setExpanded] = useState(Boolean(transaction.asset_id))
  const { data: options = [], isFetched } = useQuery({
    queryKey: ['assets'],
    queryFn: () => assets.list(),
    enabled: expanded,
    select: (list) =>
      list.filter((asset) => asset.id === linked || (takesContributions(asset) && !asset.is_archived)),
  })

  const mutation = useMutation({
    mutationFn: async (next: string) => {
      if (next) return assets.linkContributions(next, [transaction.id])
      if (linked) return assets.unlinkContribution(linked, transaction.id)
      return null
    },
    onSuccess: (_result, next) => {
      const previous = linked
      setLinked(next)
      for (const assetId of [previous, next].filter(Boolean)) refreshAfterLink(queryClient, assetId)
      toast.success(next ? t('assets.contributions.linked') : t('assets.contributions.unlinked'))
    },
    onError: (e) => toast.error(apiErrorDetail(e) ?? t('common.error')),
  })

  if (!expanded) {
    return (
      <button
        type="button"
        className="text-xs text-primary hover:text-primary/80 font-medium flex items-center gap-1"
        onClick={() => setExpanded(true)}
      >
        <Link2 size={12} aria-hidden="true" />
        {t('assets.contributions.transactionLabel')}
      </button>
    )
  }

  if (isFetched && options.length === 0 && !linked) {
    return <p className="text-xs text-muted-foreground">{t('assets.contributions.noAssets')}</p>
  }

  return (
    <section className="rounded-lg border border-border p-3 space-y-2">
      <label htmlFor={`asset-link-${transaction.id}`} className="block text-sm font-medium">
        {t('assets.contributions.transactionLabel')}
      </label>
      <select
        id={`asset-link-${transaction.id}`}
        className="bg-card border border-border focus:outline-none focus:ring-2 focus:ring-primary px-3 py-2 rounded-lg text-foreground text-sm w-full disabled:opacity-60"
        value={linked}
        disabled={mutation.isPending}
        onChange={(e) => mutation.mutate(e.target.value)}
      >
        <option value="">{t('assets.contributions.none')}</option>
        {options.map((asset) => (
          <option key={asset.id} value={asset.id}>{asset.name}</option>
        ))}
      </select>
      <p className="text-xs text-muted-foreground">{t('assets.contributions.transactionHint')}</p>
    </section>
  )
}
