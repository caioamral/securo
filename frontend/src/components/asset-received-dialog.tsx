// Marks the credits a consortium group paid back when a quota was drawn
// (ADR 0162): money no ticker names, counted as a payout in the asset's return.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { assets } from '@/lib/api'
import { formatCurrency } from '@/lib/format'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import type { AssetReceivedItem } from '@/types'

function Row({ item, action, label, busy, locale }: {
  item: AssetReceivedItem; action: () => void; label: string; busy: boolean; locale: string
}) {
  return (
    <li className="flex items-center justify-between gap-3 py-2 text-sm">
      <div className="min-w-0">
        <p className="truncate text-foreground">{item.description}</p>
        <p className="text-xs text-muted-foreground">
          {new Date(`${item.date}T00:00:00`).toLocaleDateString(locale)} · {formatCurrency(Number(item.amount), item.currency, locale)}
        </p>
      </div>
      <Button size="sm" variant="outline" disabled={busy} onClick={action}>{label}</Button>
    </li>
  )
}

export function AssetReceivedDialog({ assetId, name, open, onOpenChange }: {
  assetId: string; name: string; open: boolean; onOpenChange: (open: boolean) => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const queryClient = useQueryClient()
  const [search, setSearch] = useState('')
  const received = useQuery({ queryKey: ['asset-received', assetId], queryFn: () => assets.received(assetId), enabled: open })
  const candidates = useQuery({
    queryKey: ['asset-received', assetId, 'candidates', search],
    queryFn: () => assets.receivedCandidates(assetId, search.trim() || undefined),
    enabled: open,
  })
  const refresh = () => {
    for (const key of [['asset-received', assetId], ['assets', 'analysis'], ['asset-incomes']]) {
      void queryClient.invalidateQueries({ queryKey: key })
    }
  }
  const change = useMutation({
    mutationFn: ({ id, mark }: { id: string; mark: boolean }) =>
      mark ? assets.markReceived(assetId, [id]) : assets.unmarkReceived(assetId, id),
    onSuccess: refresh,
    onError: () => toast.error(t('assets.received.failed')),
  })
  const marked = received.data?.items ?? []

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t('assets.received.title')} · {name}</DialogTitle>
          <DialogDescription>{t('assets.received.hint')}</DialogDescription>
        </DialogHeader>
        {received.isLoading ? <Skeleton className="h-16 w-full" /> : (
          <section>
            <h3 className="text-sm font-medium">
              {t('assets.received.marked')}
              {received.data && marked.length > 0 && (
                <span className="ml-2 text-xs font-normal text-muted-foreground">
                  {t('assets.received.total', { amount: formatCurrency(Number(received.data.total), received.data.currency, locale) })}
                </span>
              )}
            </h3>
            <ul className="divide-y divide-border">
              {marked.map(item => (
                <Row key={item.transaction_id} item={item} locale={locale} busy={change.isPending}
                  label={t('assets.received.unmark')} action={() => change.mutate({ id: item.transaction_id, mark: false })} />
              ))}
            </ul>
          </section>
        )}
        <Input
          value={search}
          onChange={e => setSearch(e.target.value)}
          placeholder={t('assets.received.search')}
          aria-label={t('assets.received.search')}
        />
        {candidates.isLoading ? <Skeleton className="h-24 w-full" /> : (
          <ul className="divide-y divide-border">
            {(candidates.data ?? []).map(item => (
              <Row key={item.transaction_id} item={item} locale={locale} busy={change.isPending}
                label={t('assets.received.mark')} action={() => change.mutate({ id: item.transaction_id, mark: true })} />
            ))}
            {candidates.data?.length === 0 && (
              <li className="py-3 text-sm text-muted-foreground">{t('assets.received.none')}</li>
            )}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  )
}
