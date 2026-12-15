// Other indices to draw next to the portfolio on the Analysis tab (ADR 0165):
// a search over indices, ETFs, stocks and crypto, and the workspace's own
// custom benchmarks. The CDI has its own switch, so it counts toward the five
// the screen can compare but is not listed here.
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Pencil, Plus, Search, Trash2, X } from 'lucide-react'
import { toast } from 'sonner'

import { assets } from '@/lib/api'
import { useWorkspace } from '@/contexts/workspace-context'
import { CustomBenchmarkDialog } from '@/components/custom-benchmark-dialog'
import { EXTRA_COLORS, keyOf } from '@/lib/benchmark-keys'
import { MAX_PERFORMANCE_BENCHMARKS } from '@/lib/portfolio-performance-utils'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import type { BenchmarkMatch, CustomBenchmark } from '@/types'

function apiErrorDetail(error: unknown): string | null {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' && detail.trim() ? detail : null
}

export function BenchmarkPicker({
  workspaceId,
  selected,
  onChange,
  max = MAX_PERFORMANCE_BENCHMARKS - 1,
}: {
  workspaceId: string
  selected: BenchmarkMatch[]
  onChange: (next: BenchmarkMatch[]) => void
  max?: number
}) {
  const { t } = useTranslation()
  const { canWrite } = useWorkspace()
  const queryClient = useQueryClient()
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editingOwn, setEditingOwn] = useState<CustomBenchmark | null>(null)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [debounced, setDebounced] = useState('')
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(query.trim()), 400)
    return () => window.clearTimeout(timer)
  }, [query])
  const full = selected.length >= max
  const chosen = new Set(selected.map(keyOf))
  const search = useQuery({
    queryKey: ['benchmark-search', debounced],
    queryFn: () => assets.benchmarkSearch(debounced),
    enabled: open && debounced.length >= 2 && !full,
  })
  const own = useQuery({
    queryKey: ['custom-benchmarks', workspaceId],
    queryFn: () => assets.listCustomBenchmarks(workspaceId),
    enabled: open,
  })
  const add = (item: BenchmarkMatch) => {
    if (chosen.has(keyOf(item)) || full) return
    onChange([...selected, item])
  }
  const forget = (key: string) => onChange(selected.filter(other => keyOf(other) !== key))
  const remove = useMutation({
    mutationFn: (benchmark: CustomBenchmark) => assets.deleteCustomBenchmark(benchmark.id, workspaceId),
    onSuccess: (_, benchmark) => {
      queryClient.invalidateQueries({ queryKey: ['custom-benchmarks', workspaceId] })
      queryClient.invalidateQueries({ queryKey: ['assets'] })
      forget(`custom:${benchmark.id}`)
      toast.success(t('assets.customBenchmarkDeleted', { name: benchmark.name }))
    },
    onError: error => toast.error(apiErrorDetail(error) ?? t('assets.customBenchmarkDeleteError')),
  })
  const matches = (search.data ?? []).filter(item => !chosen.has(keyOf(item)))
  const ownItems = own.data ?? []
  const asMatch = (item: CustomBenchmark) =>
    ({ provider: 'custom', symbol: item.id, name: item.name, exchange: null }) as BenchmarkMatch

  return (
    <div className="flex flex-wrap items-center gap-2">
      {selected.map((item, index) => (
        <span
          key={keyOf(item)}
          className="inline-flex h-8 max-w-56 items-center gap-2 rounded-lg border border-primary/40 bg-accent ps-3 pe-1 text-xs font-semibold text-foreground"
        >
          <span className="size-2.5 shrink-0 rounded-full" style={{ backgroundColor: EXTRA_COLORS[index] }} />
          <span className="truncate">{item.name}</span>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={() => onChange(selected.filter(other => keyOf(other) !== keyOf(item)))}
            aria-label={t('assets.performanceRemoveBenchmark', { name: item.name })}
          >
            <X size={14} aria-hidden="true" />
          </Button>
        </span>
      ))}
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button variant="outline" size="sm" className="h-8 border-dashed text-xs" disabled={full}>
            <Plus size={14} aria-hidden="true" />
            {t('assets.analysis.otherIndex')}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-[min(24rem,calc(100vw-2rem))] space-y-3 p-3" aria-label={t('assets.analysis.otherIndex')}>
          <div className="relative">
            <Search size={16} className="absolute start-3 top-1/2 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
            <Input
              value={query}
              onChange={event => setQuery(event.target.value)}
              placeholder={t('assets.benchmarkSearchPlaceholder')}
              aria-label={t('assets.benchmarkSearchPlaceholder')}
              className="h-10 ps-9"
            />
          </div>
          {debounced.length >= 2 && (
            <div aria-live="polite" className="max-h-56 overflow-y-auto">
              {search.isFetching ? (
                <Skeleton className="h-10" />
              ) : search.isError ? (
                <p className="p-2 text-sm text-destructive">{t('assets.performanceLoadError')}</p>
              ) : matches.length === 0 ? (
                <p className="p-2 text-sm text-muted-foreground">{t('assets.benchmarkNoResults')}</p>
              ) : (
                matches.map(match => (
                  <button
                    key={keyOf(match)}
                    type="button"
                    onClick={() => add(match)}
                    className="flex min-h-11 w-full items-center gap-3 rounded-md px-2 py-2 text-start hover:bg-muted/60"
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium">{match.name}</span>
                      <span className="block text-xs text-muted-foreground">
                        {match.symbol}
                        {match.exchange ? ` · ${match.exchange}` : ''}
                      </span>
                    </span>
                    <Plus size={16} className="shrink-0 text-muted-foreground" aria-hidden="true" />
                  </button>
                ))
              )}
            </div>
          )}
          {(ownItems.length > 0 || canWrite) && (
            <div className="space-y-1 border-t border-border pt-2">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-semibold text-muted-foreground">{t('assets.customBenchmarksTitle')}</p>
                {canWrite && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-7 px-2 text-xs"
                    onClick={() => {
                      setOpen(false)
                      setEditingOwn(null)
                      setDialogOpen(true)
                    }}
                  >
                    <Plus size={13} aria-hidden="true" />
                    {t('assets.customBenchmarkCreate')}
                  </Button>
                )}
              </div>
              {ownItems.map(item => {
                const match = asMatch(item)
                const taken = chosen.has(keyOf(match))
                return (
                  <div key={item.id} className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={taken}
                      onClick={() => add(match)}
                      className="flex min-h-10 min-w-0 flex-1 items-center justify-between gap-3 rounded-md px-2 py-2 text-start text-sm hover:bg-muted/60 disabled:opacity-50"
                    >
                      <span className="truncate">{item.name}</span>
                      {!taken && <Plus size={16} className="shrink-0 text-muted-foreground" aria-hidden="true" />}
                    </button>
                    {canWrite && (
                      <>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          onClick={() => {
                            setOpen(false)
                            setEditingOwn(item)
                            setDialogOpen(true)
                          }}
                          aria-label={t('assets.customBenchmarkEditLabel', { name: item.name })}
                        >
                          <Pencil size={14} aria-hidden="true" />
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-sm"
                          disabled={remove.isPending}
                          onClick={() => remove.mutate(item)}
                          aria-label={t('assets.customBenchmarkDeleteLabel', { name: item.name })}
                          className="text-muted-foreground hover:text-destructive"
                        >
                          <Trash2 size={14} aria-hidden="true" />
                        </Button>
                      </>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </PopoverContent>
      </Popover>
      {canWrite && (
        <CustomBenchmarkDialog
          open={dialogOpen}
          onOpenChange={next => {
            setDialogOpen(next)
            if (!next) setEditingOwn(null)
          }}
          workspaceId={workspaceId}
          editing={editingOwn}
          onSaved={(saved, isNew) => {
            queryClient.invalidateQueries({ queryKey: ['custom-benchmarks', workspaceId] })
            queryClient.invalidateQueries({ queryKey: ['assets'] })
            const match = asMatch(saved)
            if (isNew) {
              if (selected.length < max) onChange([...selected, match])
              else toast.info(t('assets.performanceBenchmarkLimit'))
            } else if (chosen.has(keyOf(match))) {
              onChange(selected.map(item => (keyOf(item) === keyOf(match) ? match : item)))
            }
          }}
        />
      )}
    </div>
  )
}
