import type { GettingStartedProgress } from '@/types'

/**
 * The guided trail after the first-run conversation (ADR 0101): five steps
 * in a fixed order, each using what the one before left behind.
 */
export const TRAIL_STEPS = ['transactions', 'rules', 'budget', 'insight', 'assets'] as const
export type TrailStep = (typeof TRAIL_STEPS)[number]

export const TRAIL_PATH = '/comecar'

export function trailPath(step: TrailStep): string {
  return `${TRAIL_PATH}/${step}`
}

export function isTrailStep(value: string | undefined): value is TrailStep {
  return TRAIL_STEPS.includes(value as TrailStep)
}

/** Which steps are done, read from the workspace's rows and marks. */
export function trailDone(progress: GettingStartedProgress): Record<TrailStep, boolean> {
  return {
    transactions: progress.transactions,
    rules: Boolean(progress.rules_reviewed),
    budget: progress.budget,
    insight: Boolean(progress.insight_seen),
    assets: Boolean(progress.assets),
  }
}

/** The first step not done, or null when the trail is over. */
export function nextTrailStep(progress: GettingStartedProgress): TrailStep | null {
  const done = trailDone(progress)
  return TRAIL_STEPS.find((step) => !done[step]) ?? null
}

/** The trail is still worth offering: not dismissed and not finished. */
export function trailOpen(progress: GettingStartedProgress): boolean {
  return !progress.trail_dismissed && nextTrailStep(progress) !== null
}

/** The step after this one, or null on the last. */
export function stepAfter(step: TrailStep): TrailStep | null {
  return TRAIL_STEPS[TRAIL_STEPS.indexOf(step) + 1] ?? null
}

export function stepBefore(step: TrailStep): TrailStep | null {
  const index = TRAIL_STEPS.indexOf(step)
  return index > 0 ? TRAIL_STEPS[index - 1] : null
}
