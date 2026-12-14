// Saved selections of holdings for the Analysis return (ADR 0166): a name over
// a set of holdings, kept in the user's preferences per workspace, as the
// Performance tab did. A view saved there may name a whole wallet (group); it
// is read here as the holdings that wallet holds.
import { useMemo, useState } from 'react'
import { Bookmark, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { auth as authApi } from '@/lib/api'
import { useAuth } from '@/contexts/auth-context'
import {
  isSameSelection,
  newViewId,
  readSavedViews,
  withSavedViews,
  type PerformanceView,
} from '@/lib/portfolio-performance-utils'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

interface Pickable {
  id: string
  group_id?: string | null
}

export function SavedViews({
  workspaceId,
  pickable,
  picked,
  setPicked,
}: {
  workspaceId: string
  pickable: Pickable[]
  picked: string[]
  setPicked: (ids: string[]) => void
}) {
  const { t } = useTranslation()
  const { user, updateUser } = useAuth()
  const [name, setName] = useState('')
  const [saving, setSaving] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const views = useMemo(() => readSavedViews(user?.preferences, workspaceId), [user?.preferences, workspaceId])

  // The holdings a view reads as: its own plus those of its wallets, still here.
  const membersOf = (view: PerformanceView): string[] => {
    const ids = new Set(pickable.map(asset => asset.id))
    const fromWallets = pickable
      .filter(asset => asset.group_id && view.walletIds.includes(asset.group_id))
      .map(asset => asset.id)
    return [...new Set([...view.assetIds, ...fromWallets])].filter(id => ids.has(id))
  }
  const matches = (view: PerformanceView) => isSameSelection({ walletIds: [], assetIds: membersOf(view) }, [], picked)
  const active = views.find(matches)
  const editing = views.find(view => view.id === editingId)

  // The preferences are read fresh right before the write, so a view saved from
  // another tab since this one loaded is kept.
  const store = async (change: (current: PerformanceView[]) => PerformanceView[] | null) => {
    setSaving(true)
    try {
      const fresh = await authApi.me()
      const next = change(readSavedViews(fresh.preferences, workspaceId))
      if (!next) {
        updateUser(fresh)
        return false
      }
      updateUser(await authApi.updateMe({ preferences: withSavedViews(fresh.preferences, workspaceId, next) }))
      return true
    } catch {
      toast.error(t('assets.performanceViewSaveError'))
      return false
    } finally {
      setSaving(false)
    }
  }

  const saveNew = async () => {
    const trimmed = name.trim()
    if (!trimmed || picked.length === 0) return
    const view: PerformanceView = { id: newViewId(), name: trimmed, walletIds: [], assetIds: [...picked] }
    if (await store(current => [...current, view])) {
      setEditingId(view.id)
      setName('')
      toast.success(t('assets.performanceViewSaved', { name: trimmed }))
    }
  }

  const update = async () => {
    if (!editing) return
    let gone = false
    const done = await store(current => {
      if (!current.some(view => view.id === editing.id)) {
        gone = true
        return null
      }
      return current.map(view => (view.id === editing.id ? { ...view, walletIds: [], assetIds: [...picked] } : view))
    })
    if (done) toast.success(t('assets.performanceViewSaved', { name: editing.name }))
    else if (gone) {
      setEditingId(null)
      toast.error(t('assets.performanceViewGone', { name: editing.name }))
    }
  }

  const remove = async (view: PerformanceView) => {
    if (await store(current => current.filter(item => item.id !== view.id))) {
      if (editingId === view.id) setEditingId(null)
      toast.success(t('assets.performanceViewDeleted', { name: view.name }))
    }
  }

  return (
    <div className="space-y-2 border-b border-border pb-2">
      {views.length > 0 && (
        <ul className="space-y-1">
          {views.map(view => (
            <li key={view.id} className="flex items-center gap-1">
              <button
                type="button"
                aria-pressed={active?.id === view.id}
                onClick={() => {
                  setPicked(membersOf(view))
                  setEditingId(view.id)
                }}
                className={`flex min-h-8 min-w-0 flex-1 items-center gap-2 rounded-md px-2 text-start text-sm hover:bg-muted/60 ${active?.id === view.id ? 'bg-accent font-semibold' : ''}`}
              >
                <Bookmark size={13} className="shrink-0" aria-hidden="true" />
                <span className="truncate">{view.name}</span>
              </button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                disabled={saving}
                onClick={() => remove(view)}
                aria-label={t('assets.performanceViewDelete', { name: view.name })}
                className="text-muted-foreground hover:text-destructive"
              >
                <Trash2 size={14} aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      )}
      {editing && !matches(editing) && picked.length > 0 && (
        <Button type="button" variant="outline" size="sm" className="h-7 w-full text-xs" disabled={saving} onClick={update}>
          {t('assets.performanceViewUpdate', { name: editing.name })}
        </Button>
      )}
      {picked.length > 0 && !active && (
        <div className="flex gap-2">
          <Input
            value={name}
            onChange={event => setName(event.target.value)}
            placeholder={t('assets.performanceViewNamePlaceholder')}
            aria-label={t('assets.performanceViewNamePlaceholder')}
            className="h-8 text-xs"
            maxLength={60}
          />
          <Button type="button" size="sm" className="h-8 text-xs" disabled={saving || !name.trim()} onClick={saveNew}>
            {t('assets.performanceViewSave')}
          </Button>
        </div>
      )}
    </div>
  )
}
