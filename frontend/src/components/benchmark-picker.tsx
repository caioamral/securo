// Other indices to draw next to the portfolio on the Analysis tab (ADR 0165):
// a search over indices, ETFs, stocks and crypto, and the workspace's own
// custom benchmarks. The CDI has its own switch, so it counts toward the five
// the screen can compare but is not listed here.
import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Plus, Search, X } from 'lucide-react'

import { assets } from '@/lib/api'
import { EXTRA_COLORS, keyOf } from '@/lib/benchmark-keys'
import { MAX_PERFORMANCE_BENCHMARKS } from '@/lib/portfolio-performance-utils'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import type { BenchmarkMatch } from '@/types'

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
  const matches = (search.data ?? []).filter(item => !chosen.has(keyOf(item)))
  const ownMatches = (own.data ?? [])
    .map(item => ({ provider: 'custom', symbol: item.id, name: item.name, exchange: null }) as BenchmarkMatch)
    .filter(item => !chosen.has(keyOf(item)))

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
          {ownMatches.length > 0 && (
            <div className="space-y-1 border-t border-border pt-2">
              <p className="text-xs font-semibold text-muted-foreground">{t('assets.customBenchmarksTitle')}</p>
              {ownMatches.map(match => (
                <button
                  key={keyOf(match)}
                  type="button"
                  onClick={() => add(match)}
                  className="flex min-h-10 w-full items-center justify-between gap-3 rounded-md px-2 py-2 text-start text-sm hover:bg-muted/60"
                >
                  <span className="truncate">{match.name}</span>
                  <Plus size={16} className="shrink-0 text-muted-foreground" aria-hidden="true" />
                </button>
              ))}
            </div>
          )}
        </PopoverContent>
      </Popover>
    </div>
  )
}
