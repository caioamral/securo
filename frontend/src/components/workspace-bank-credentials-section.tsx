import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { KeyRound } from 'lucide-react'
import { workspaceBankCredentials } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

const PROVIDER = 'pluggy'
const QUERY_KEY = ['workspace-bank-credentials']

/**
 * The workspace's own Pluggy application (ADR 0109). New connections here are
 * made on it, counted on its holder's Pluggy plan; connections made before
 * keep running on the application they were made on. Values are never read
 * back: the inputs only ever replace them.
 */
export function WorkspaceBankCredentialsSection({ canEdit }: { canEdit: boolean }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { data: providers } = useQuery({ queryKey: QUERY_KEY, queryFn: () => workspaceBankCredentials.list() })
  const status = providers?.find(p => p.name === PROVIDER)
  const [clientId, setClientId] = useState('')
  const [clientSecret, setClientSecret] = useState('')

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: QUERY_KEY })
    // The connect dialog reads which providers this workspace can use.
    queryClient.invalidateQueries({ queryKey: ['connections', 'providers'] })
  }

  const save = useMutation({
    mutationFn: () => workspaceBankCredentials.save(PROVIDER, {
      pluggy_client_id: clientId.trim(),
      pluggy_client_secret: clientSecret.trim(),
    }),
    onSuccess: () => {
      setClientId('')
      setClientSecret('')
      toast.success(t('workspace.bankCredentials.saved'))
      refresh()
    },
    onError: () => toast.error(t('workspace.bankCredentials.saveError')),
  })

  const clear = useMutation({
    mutationFn: () => workspaceBankCredentials.clear(PROVIDER),
    onSuccess: () => {
      toast.success(t('workspace.bankCredentials.removed'))
      refresh()
    },
    onError: () => toast.error(t('workspace.bankCredentials.removeError')),
  })

  if (!status) return null
  const statusText = status.configured
    ? t('workspace.bankCredentials.statusOwn')
    : status.instance_configured
      ? t('workspace.bankCredentials.statusInstance')
      : t('workspace.bankCredentials.statusNone')
  const editable = canEdit && status.can_store_secrets

  return (
    <section className="space-y-4 rounded-xl border bg-card p-6" data-testid="workspace-bank-credentials">
      <div className="flex items-center gap-2">
        <KeyRound className="h-4 w-4 text-muted-foreground" />
        <h2 className="text-base font-semibold">{t('workspace.bankCredentials.title')}</h2>
      </div>
      <p className="text-sm text-muted-foreground">{t('workspace.bankCredentials.description')}</p>
      <p className="rounded-lg border border-border bg-muted/40 px-3 py-2 text-xs text-foreground">{statusText}</p>

      {!status.can_store_secrets && (
        <p className="text-xs text-amber-700 dark:text-amber-400">{t('workspace.bankCredentials.secretStorage')}</p>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="workspace-pluggy-client-id">{t('workspace.bankCredentials.clientId')}</Label>
          <Input
            id="workspace-pluggy-client-id"
            value={clientId}
            autoComplete="off"
            disabled={!editable}
            placeholder={status.configured ? t('workspace.bankCredentials.savedPlaceholder') : ''}
            onChange={(e) => setClientId(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="workspace-pluggy-client-secret">{t('workspace.bankCredentials.clientSecret')}</Label>
          <Input
            id="workspace-pluggy-client-secret"
            type="password"
            value={clientSecret}
            autoComplete="new-password"
            disabled={!editable}
            placeholder={status.configured ? t('workspace.bankCredentials.savedPlaceholder') : ''}
            onChange={(e) => setClientSecret(e.target.value)}
          />
        </div>
      </div>

      <p className="text-xs text-muted-foreground">{t('workspace.bankCredentials.newOnly')}</p>
      {status.connections > 0 && (
        <p className="text-xs text-amber-700 dark:text-amber-400">
          {t('workspace.bankCredentials.connectionsWarning', { count: status.connections })}
        </p>
      )}

      {editable && (
        <div className="flex justify-end gap-2">
          {status.configured && (
            <Button size="sm" variant="outline" disabled={clear.isPending} onClick={() => clear.mutate()}>
              {t('workspace.bankCredentials.remove')}
            </Button>
          )}
          <Button
            size="sm"
            disabled={save.isPending || !clientId.trim() || !clientSecret.trim()}
            onClick={() => save.mutate()}
          >
            {t('common.save')}
          </Button>
        </div>
      )}
    </section>
  )
}
