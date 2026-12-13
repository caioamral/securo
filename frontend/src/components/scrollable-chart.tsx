import { useLayoutEffect, useRef, type ReactNode } from 'react'

/** Width each month gets on a chart before it scrolls sideways. */
export const CHART_MONTH_WIDTH = 40

/**
 * A chart that keeps a minimum width per point: when the points do not fit
 * the card (24 or 36 months on a laptop, 12 on a phone), the plot scrolls
 * sideways instead of squeezing the months and cutting the labels at the
 * edge. `axis` is a chart drawn with the same data and margins that shows
 * only the y axis: it stays put on the left while the plot scrolls, so the
 * scale is always in view. `start` is where the plot opens: the latest
 * months at the right end, or the first ones.
 */
export function ScrollableChart({
  points,
  pointWidth = CHART_MONTH_WIDTH,
  axis,
  axisWidth,
  start = 'end',
  className = 'h-56',
  children,
}: {
  points: number
  pointWidth?: number
  axis: ReactNode
  axisWidth: number
  start?: 'start' | 'end'
  className?: string
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const el = ref.current
    if (el) el.scrollLeft = start === 'end' ? el.scrollWidth : 0
  }, [points, start])
  return (
    <div className={`flex ${className}`} aria-hidden="true">
      <div className="h-full shrink-0" style={{ width: axisWidth }}>
        {axis}
      </div>
      <div ref={ref} className="h-full min-w-0 flex-1 overflow-x-auto overflow-y-hidden" data-testid="scrollable-chart">
        <div className="h-full" style={{ minWidth: points * pointWidth }}>
          {children}
        </div>
      </div>
    </div>
  )
}
