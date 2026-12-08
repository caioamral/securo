import { useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Pencil } from 'lucide-react'
import { toast } from 'sonner'

import { Hint } from '@/components/ui/tooltip'
import { useWorkspace } from '@/contexts/workspace-context'
import { recurring as recurringApi } from '@/lib/api'

type Scope = 'installment' | 'card_recurring'

// The query each list reads, so a new name shows without a reload.
const QUERY_OF: Record<Scope, string> = {
  installment: 'installments-overview',
  card_recurring: 'card-recurring',
}

/** A name the person can change: what they typed, or else what the statement
 *  prints. Saving it blank gives the printed name back. */
export function EditableName({
  scope,
  itemKey,
  original,
  displayName,
  className,
}: {
  scope: Scope
  itemKey: string
  original: string
  displayName?: string | null
  className?: string
}) {
  const { t } = useTranslation()
  const { canWrite } = useWorkspace()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  // Enter and blur both save; once saved or cancelled the other must not.
  const settled = useRef(false)
  const shown = displayName || original

  const save = useMutation({
    mutationFn: (name: string) => recurringApi.setDisplayName(scope, itemKey, name),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [QUERY_OF[scope]] }),
    onError: () => toast.error(t('recurringOverview.nameError')),
  })

  const finish = (commit: boolean) => {
    if (settled.current) return
    settled.current = true
    setEditing(false)
    if (commit && draft.trim() !== (displayName ?? '').trim() && draft.trim() !== original) {
      save.mutate(draft.trim())
    }
  }

  if (editing) {
    return (
      <input
        autoFocus
        value={draft}
        maxLength={120}
        aria-label={t('recurringOverview.editName')}
        placeholder={original}
        onFocus={(e) => e.currentTarget.select()}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => finish(true)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') finish(true)
          if (e.key === 'Escape') finish(false)
        }}
        className="h-7 w-full min-w-0 max-w-xs rounded-md border border-input bg-card px-2 text-sm outline-none focus-visible:ring-[2px] focus-visible:ring-ring/30"
      />
    )
  }

  return (
    <span className="flex min-w-0 items-center gap-1">
      <span className={className ?? 'truncate'}>{shown}</span>
      {canWrite && (
        <Hint label={t('recurringOverview.editName')}>
          <button
            type="button"
            aria-label={t('recurringOverview.editName')}
            onClick={() => {
              settled.current = false
              setDraft(shown)
              setEditing(true)
            }}
            className="shrink-0 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <Pencil className="h-3 w-3" aria-hidden />
          </button>
        </Hint>
      )}
    </span>
  )
}
