/** Marks this browser's session as a public demo's (ADR 0101). */
export const DEMO_SESSION_KEY = 'securo.demo'

/** Set once this browser has seen the demo's pretend first-run tour (ADR 0113). */
export const DEMO_TOUR_KEY = 'securo.demo.tour'

export function demoTourSeen(): boolean {
  try {
    return localStorage.getItem(DEMO_TOUR_KEY) === '1'
  } catch {
    return true
  }
}

export function markDemoTourSeen(): void {
  try {
    localStorage.setItem(DEMO_TOUR_KEY, '1')
  } catch {
    // Storage is blocked: the tour will simply show again.
  }
}
