import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { isAxiosError } from 'axios'
import { useAuth } from '@/contexts/auth-context'
import { WORKSPACE_STORAGE_KEY, demo } from '@/lib/api'
import { DEMO_SESSION_KEY } from '@/lib/demo-session'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { ShellLogo } from '@/components/shell-logo'

type Failure = 'full' | 'busy' | 'unavailable'

function failureOf(error: unknown): Failure {
  if (isAxiosError(error)) {
    if (error.response?.status === 429) return 'busy'
    const detail = error.response?.data?.detail as { code?: string } | undefined
    if (error.response?.status === 503 && detail?.code === 'full') return 'full'
  }
  return 'unavailable'
}

/**
 * The public demo (ADR 0101): no sign-in. Opens a throwaway account with the
 * demo's fictional data and goes to the dashboard; a session this browser
 * already holds is kept, so a visitor comes back to their own changes.
 */
export default function DemoPage() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const { token, user, isLoading, loginWithToken } = useAuth()
  const [failure, setFailure] = useState<Failure | null>(null)
  const started = useRef(false)

  useEffect(() => {
    if (isLoading || started.current) return
    if (token && user) {
      navigate('/', { replace: true })
      return
    }
    if (token) return
    started.current = true
    demo
      .start(i18n.resolvedLanguage ?? i18n.language)
      .then(({ access_token }) => {
        localStorage.setItem(DEMO_SESSION_KEY, '1')
        localStorage.removeItem(WORKSPACE_STORAGE_KEY)
        loginWithToken(access_token)
        navigate('/', { replace: true })
      })
      .catch((error) => setFailure(failureOf(error)))
  }, [token, user, isLoading, i18n.resolvedLanguage, i18n.language, loginWithToken, navigate])

  return (
    <div className="flex min-h-dvh items-center justify-center bg-background p-4">
      <Card className="w-full max-w-sm">
        <CardContent className="flex flex-col items-center gap-4 py-8 text-center">
          <ShellLogo size={40} />
          {failure ? (
            <>
              <p className="text-sm text-muted-foreground" role="alert">
                {t(`demo.failure.${failure}`)}
              </p>
              <Button asChild variant="outline">
                <Link to="/login">{t('demo.backToLogin')}</Link>
              </Button>
            </>
          ) : (
            <>
              <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-primary" aria-hidden="true" />
              <p className="text-sm text-muted-foreground" role="status">
                {t('demo.preparing')}
              </p>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
