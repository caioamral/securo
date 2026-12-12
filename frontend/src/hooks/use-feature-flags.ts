import { useContext } from 'react'
import { useQuery } from '@tanstack/react-query'
import { info } from '@/lib/api'
import { DemoSessionContext } from '@/contexts/demo-session-context'

/**
 * Reads /api/info once per session. Optional modules (agents, etc.) check
 * the returned flags so their nav items / routes stay hidden when the
 * server has the feature disabled.
 */
export function useFeatureFlags() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['app-info'],
    queryFn: () => info.get(),
    staleTime: 1000 * 60 * 60,
  })
  // A public demo's visitor (ADR 0101) reaches none of the optional modules
  // that spend money or call out: they read as off for that session.
  const isDemo = useContext(DemoSessionContext)
  const optional = (flag: boolean | undefined) => !isDemo && !!flag
  return {
    isLoading,
    /** The flags couldn't be read: every feature reads as off, though it may not be. */
    isError: isError && data === undefined,
    /** The flags were read: off means off. */
    isKnown: data !== undefined,
    agentsEnabled: optional(data?.features?.agents),
    // On unless the server says otherwise, matching the backend default.
    benchmarksEnabled: !isDemo && data?.features?.performance_benchmarks !== false,
    pluginsEnabled: optional(data?.features?.plugins),
    documentAiEnabled: optional(data?.features?.document_ai),
    /** Voice input can be turned on per workspace, in its settings (ADR 0066). */
    voiceInputEnabled: optional(data?.features?.voice_input),
    /** An agent can categorize what the rules leave uncategorized (ADR 0076). */
    categoryFallbackEnabled: optional(data?.features?.category_fallback),
    /** People pick the agent on the rules page (never on a managed instance). */
    categoryFallbackConfigurable: optional(data?.features?.category_fallback_settings),
    /** A hosted instance (ADR 0045): the shell hides what only a self-hoster acts on. */
    managedInstance: !!data?.features?.managed,
    /** The sign-in page offers the public demo (ADR 0101). */
    demoEnabled: !!data?.features?.demo,
    /** This session is a public demo's visitor (ADR 0101). */
    isDemo,
    /** A workspace's owner may give it its own Pluggy application (ADR 0109). */
    workspaceBankCredentialsEnabled: !!data?.features?.workspace_bank_credentials,
    /** The operator's page for the account holder's subscription; null when there is none. */
    accountManagementUrl: data?.account_management_url || null,
  }
}
