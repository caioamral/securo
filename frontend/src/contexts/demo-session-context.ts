import { createContext } from 'react'

/**
 * Whether the signed-in account is a public demo's visitor (ADR 0101).
 * Provided by `AuthProvider`; apart from the auth context so code that only
 * needs this answer reads false, not an error, where no provider is mounted.
 */
export const DemoSessionContext = createContext(false)
