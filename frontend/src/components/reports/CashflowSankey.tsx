import { ltrAmount } from '@/lib/format'
import {
  LABEL_LINE_HEIGHT,
  columnLabelSpan,
  placeColumnLabels,
  wrapLabelLines,
  type ColumnLabelPlacement,
} from '@/lib/sankey-labels'
import { useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import {
  sankey as d3Sankey,
  sankeyLinkHorizontal,
  sankeyJustify,
  type SankeyGraph,
} from 'd3-sankey'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import type { ReportCompositionItem } from '@/types'

// Colour carries MEANING, not category identity: green = money in, red = money
// out, gray = uncategorised/folded. Tinting by category (the old approach) made
// a green "Groceries" expense look like green "Salary" income — the direction of
// flow was invisible. Category identity is carried by the always-on labels
// instead. Links fade from their source colour to their target colour, so an
// expense flow visibly turns from green (cash flow) to red at the category.
const INCOME_COLOR = 'var(--chart-income)' // emerald: money in
const EXPENSE_COLOR = 'var(--chart-expense)' // rose: money out
const INVEST_COLOR = 'var(--chart-5)' // sky blue: money set aside (investments)
const PEOPLE_COLOR = 'var(--chart-6)' // violet: paid for other people, or paid back by them
const CENTER_COLOR = 'color-mix(in srgb, var(--chart-income), black 18%)' // deeper emerald: the cash-flow hub
const SURPLUS_COLOR = 'var(--chart-income)' // emerald: leftover income
const DEFICIT_COLOR = 'var(--chart-2)' // amber: overspend drawn from reserves
const NEUTRAL_COLOR = 'var(--chart-muted)' // gray: uncategorised / folded long tail

// Keep the diagram legible: personal-finance Sankeys read best at ~a dozen
// streams per side. Beyond this we fold the smallest categories into "Other".
const MAX_NODES_PER_SIDE = 9

const NODE_WIDTH = 16
const NODE_PADDING = 16
const TOP_GUTTER = 30 // header room above the nodes for the centre label

/** Shared empty map, so a chart with no width keeps a stable reference. */
const NO_LABELS = new Map<number, ColumnLabelPlacement>()

interface SankeyNodeDatum {
  id: string
  name: string
  color: string
  side: 'income' | 'center' | 'expense' | 'investment' | 'people'
  /** What the node stands for: one item, or the ones folded into it. */
  items?: ReportCompositionItem[]
  /** How much of its value is forecast. */
  forecast?: number
}

interface SankeyLinkDatum {
  source: number
  target: number
  value: number
}

const forecastOf = (items: ReportCompositionItem[]) => items.reduce((sum, item) => sum + (item.forecast ?? 0), 0)

// What the cursor is isolating. A plain node hover lights its own flows; the
// two halves of the centre bar light *all* expenses or the surplus at once —
// the "show me everything I spent" gesture the single bar couldn't offer.
type Hover =
  | { kind: 'node'; index: number }
  | { kind: 'expenses' }
  | { kind: 'investments' }
  | { kind: 'people' }
  | { kind: 'surplus' }

function formatMoney(value: number, currency: string, locale: string, compact: boolean) {
  return ltrAmount(new Intl.NumberFormat(locale, {
    style: 'currency',
    currency,
    notation: compact ? 'compact' : 'standard',
    maximumFractionDigits: compact ? 1 : 0,
  }).format(value))
}

interface FoldedItem extends ReportCompositionItem {
  items: ReportCompositionItem[]
}

/** Sort largest-first, then fold everything past the cap into a single "Other". */
function collapse(items: ReportCompositionItem[], otherLabel: string): FoldedItem[] {
  const sorted = [...items].sort((a, b) => b.value - a.value)
  const alone = (item: ReportCompositionItem): FoldedItem => ({ ...item, items: [item] })
  if (sorted.length <= MAX_NODES_PER_SIDE) return sorted.map(alone)
  const top = sorted.slice(0, MAX_NODES_PER_SIDE - 1).map(alone)
  const rest = sorted.slice(MAX_NODES_PER_SIDE - 1)
  const otherValue = rest.reduce((s, c) => s + c.value, 0)
  return [
    ...top,
    { key: 'other', label: otherLabel, value: otherValue, color: NEUTRAL_COLOR, group: rest[0].group, items: rest },
  ]
}

interface CashflowSankeyProps {
  composition: ReportCompositionItem[]
  currency: string
  locale: string
  /** Opens a node, by click, tap, Enter or Space: the item it stands for, or
   *  the ones folded into "Other". Surplus and deficit have none. */
  onSelect?: (items: ReportCompositionItem[]) => void
}

/** Groups of `composition`: `income`, `withdrawals` (folded into one node) and
 *  `moved_in` (each its own node) come in; `expenses` and `investments` go out.
 *  `people_in` and `people_out` are other people's money, a node each. */
export function CashflowSankey({ composition, currency, locale, onSelect }: CashflowSankeyProps) {
  const { t } = useTranslation()
  const { privacyMode, MASK } = usePrivacyMode()
  const containerRef = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [hover, setHover] = useState<Hover | null>(null)

  // Measured before the first paint, so the chart never shows a blank frame:
  // the observer's first report comes only after it.
  useLayoutEffect(() => {
    const el = containerRef.current
    if (!el) return
    setWidth(el.getBoundingClientRect().width)
    const observer = new ResizeObserver((entries) => {
      setWidth(entries[0].contentRect.width)
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  const { nodes: rawNodes, links: rawLinks, hasData } = useMemo(() => {
    const income = collapse(
      composition.filter((c) => c.group === 'income' && c.value > 0),
      t('reports.mapOthers'),
    )
    const expense = collapse(
      composition.filter((c) => c.group === 'expenses' && c.value > 0),
      t('reports.mapOthers'),
    )
    // Investments are a third outflow lane — money set aside, neither spent nor
    // surplus. Treated like Sure's "Investment Contributions" node.
    const investment = collapse(
      composition.filter((c) => c.group === 'investments' && c.value > 0),
      t('reports.mapOthers'),
    )

    // Money taken out of investments pays for the month without being income
    // (#1418). It enters as one source beside income, so spending it shows as
    // drawn from savings rather than as a deficit.
    const withdrawals = composition.filter((c) => c.group === 'withdrawals' && c.value > 0)
    const totalWithdraw = withdrawals.reduce((s, c) => s + c.value, 0)
    // Other money that came in without being earned: a loan paid back, a
    // redemption filed on its own. Blue like the money it is the return of.
    const movedIn = collapse(
      composition.filter((c) => c.group === 'moved_in' && c.value > 0),
      t('reports.mapOthers'),
    )

    // Other people's money: what they paid back, and what was paid for them (ADR 0230).
    const peopleIn = collapse(
      composition.filter((c) => c.group === 'people_in' && c.value > 0),
      t('reports.mapOtherPeople'),
    )
    const peopleOut = collapse(
      composition.filter((c) => c.group === 'people_out' && c.value > 0),
      t('reports.mapOtherPeople'),
    )

    if (
      income.length === 0 && expense.length === 0 && investment.length === 0 && totalWithdraw === 0 &&
      movedIn.length === 0 && peopleIn.length === 0 && peopleOut.length === 0
    ) {
      return { nodes: [] as SankeyNodeDatum[], links: [] as SankeyLinkDatum[], hasData: false }
    }

    const totalIncome = income.reduce((s, c) => s + c.value, 0)
    const totalExpense = expense.reduce((s, c) => s + c.value, 0)
    const totalInvest = investment.reduce((s, c) => s + c.value, 0)
    // Surplus is what's left after BOTH spending and investing — so investing
    // shrinks surplus instead of silently inflating it.
    const totalMovedIn = movedIn.reduce((s, c) => s + c.value, 0)
    // Under half a cent it is only what adding floats leaves behind.
    const totalPeople = peopleIn.reduce((s, c) => s + c.value, 0) - peopleOut.reduce((s, c) => s + c.value, 0)
    const left = totalIncome + totalWithdraw + totalMovedIn + totalPeople - totalExpense - totalInvest
    const net = Math.abs(left) < 0.005 ? 0 : left

    const nodes: SankeyNodeDatum[] = []
    const links: SankeyLinkDatum[] = []
    const indexOf = new Map<string, number>()
    const pushNode = (n: SankeyNodeDatum) => {
      indexOf.set(n.id, nodes.length)
      nodes.push(n)
      return nodes.length - 1
    }

    const labelFor = (c: ReportCompositionItem) =>
      c.key === 'uncategorized' ? t('reports.uncategorized')
        : c.key === 'other' ? t('reports.mapOthers')
          : c.label
    const isNeutral = (c: ReportCompositionItem) => ['uncategorized', 'untyped', 'other'].includes(c.key)

    income.forEach((c, i) =>
      pushNode({
        id: `in-${c.key}-${i}`,
        name: labelFor(c),
        color: isNeutral(c) ? NEUTRAL_COLOR : INCOME_COLOR,
        side: 'income',
        items: c.items,
        forecast: forecastOf(c.items),
      }),
    )

    if (totalWithdraw > 0) {
      pushNode({
        id: 'withdrawals',
        name: t('reports.investmentWithdrawals'),
        color: INVEST_COLOR,
        side: 'income',
        items: withdrawals,
        forecast: forecastOf(withdrawals),
      })
    }

    movedIn.forEach((c, i) =>
      pushNode({
        id: `mv-${c.key}-${i}`,
        name: labelFor(c),
        color: isNeutral(c) ? NEUTRAL_COLOR : INVEST_COLOR,
        side: 'income',
        items: c.items,
        forecast: forecastOf(c.items),
      }),
    )

    const pushPerson = (prefix: string, side: SankeyNodeDatum['side']) => (c: FoldedItem, i: number) =>
      pushNode({
        id: `${prefix}-${c.key}-${i}`,
        name: c.label,
        color: c.key === 'other' ? NEUTRAL_COLOR : PEOPLE_COLOR,
        side,
        items: c.items,
        forecast: forecastOf(c.items),
      })
    peopleIn.forEach(pushPerson('pb', 'income'))

    // Deficit appears as an inflow on the income side so the centre balances.
    if (net < 0) {
      pushNode({ id: 'deficit', name: t('reports.deficit'), color: DEFICIT_COLOR, side: 'income' })
    }

    const centerIdx = pushNode({
      id: 'center',
      name: t('reports.cashFlowNode'),
      color: CENTER_COLOR,
      side: 'center',
    })

    // Right column, top → bottom: expenses (red), investments (teal), surplus
    // (green) — matching the centre bar's stacked split.
    expense.forEach((c, i) =>
      pushNode({
        id: `ex-${c.key}-${i}`,
        name: labelFor(c),
        color: isNeutral(c) ? NEUTRAL_COLOR : EXPENSE_COLOR,
        side: 'expense',
        items: c.items,
        forecast: forecastOf(c.items),
      }),
    )

    investment.forEach((c, i) =>
      pushNode({
        id: `inv-${c.key}-${i}`,
        name: c.key === 'other' ? t('reports.mapOthers') : c.label,
        color: c.key === 'other' ? NEUTRAL_COLOR : INVEST_COLOR,
        side: 'investment',
        items: c.items,
        forecast: forecastOf(c.items),
      }),
    )

    peopleOut.forEach(pushPerson('ad', 'people'))

    if (net > 0) {
      pushNode({ id: 'surplus', name: t('reports.surplus'), color: SURPLUS_COLOR, side: 'expense' })
    }

    income.forEach((c, i) =>
      links.push({ source: indexOf.get(`in-${c.key}-${i}`)!, target: centerIdx, value: c.value }),
    )
    if (totalWithdraw > 0) {
      links.push({ source: indexOf.get('withdrawals')!, target: centerIdx, value: totalWithdraw })
    }
    movedIn.forEach((c, i) =>
      links.push({ source: indexOf.get(`mv-${c.key}-${i}`)!, target: centerIdx, value: c.value }),
    )
    peopleIn.forEach((c, i) =>
      links.push({ source: indexOf.get(`pb-${c.key}-${i}`)!, target: centerIdx, value: c.value }),
    )
    if (net < 0) {
      links.push({ source: indexOf.get('deficit')!, target: centerIdx, value: -net })
    }
    expense.forEach((c, i) =>
      links.push({ source: centerIdx, target: indexOf.get(`ex-${c.key}-${i}`)!, value: c.value }),
    )
    investment.forEach((c, i) =>
      links.push({ source: centerIdx, target: indexOf.get(`inv-${c.key}-${i}`)!, value: c.value }),
    )
    peopleOut.forEach((c, i) =>
      links.push({ source: centerIdx, target: indexOf.get(`ad-${c.key}-${i}`)!, value: c.value }),
    )
    if (net > 0) {
      links.push({ source: centerIdx, target: indexOf.get('surplus')!, value: net })
    }

    return { nodes, links, hasData: true }
  }, [composition, t])

  // Tall enough that the busier side's nodes don't crowd; grows with node count.
  const maxSide = useMemo(() => {
    const incomeCount = rawNodes.filter((n) => n.side === 'income').length
    const outflowCount = rawNodes.filter((n) => n.side !== 'income' && n.side !== 'center').length
    return Math.max(incomeCount, outflowCount, 1)
  }, [rawNodes])
  // The height the chart starts from, before its labels may ask for more. It
  // does not depend on the width, so it is known before the chart is measured.
  const baseHeight = Math.min(780, Math.max(380, maxSide * 60))

  // Always-on labels: wrap each name into the gap it has before the centre bar
  // and stack the blocks so a long name neither runs under the bar nor into
  // the label below it. On a phone the gap is about 100px, narrower than
  // "Investment withdrawals", which used to come out cut (#287). The labels
  // hang off their nodes, so the chart is laid out, measured and laid out again
  // when the columns need more height than the node spacing asked for.
  const chart = useMemo(() => {
    if (!hasData || width === 0) return null
    const build = (chartHeight: number) => {
      const generator = d3Sankey<SankeyNodeDatum, SankeyLinkDatum>()
        .nodeWidth(NODE_WIDTH)
        .nodePadding(NODE_PADDING)
        .nodeAlign(sankeyJustify)
        .extent([
          [8, TOP_GUTTER],
          [width - 8, chartHeight - 14],
        ])
      // d3-sankey mutates its input — clone so re-renders stay pure.
      return generator({
        nodes: rawNodes.map((n) => ({ ...n })),
        links: rawLinks.map((l) => ({ ...l })),
      })
    }
    const columnsFor = (current: SankeyGraph<SankeyNodeDatum, SankeyLinkDatum>) => {
      const centre = current.nodes.find((n) => n.id === 'center')
      const sideNodes = current.nodes.filter((n) => n.id !== 'center')
      return [true, false].map((onLeft) => {
        const column = sideNodes
          .filter((n) => ((n.x0 ?? 0) < width / 2) === onLeft)
          .sort((a, b) => ((a.y0! + a.y1!) / 2) - ((b.y0! + b.y1!) / 2))
        // The label starts 8px off the node and the centre bar gets 8px of its
        // own, so the usable width is the distance between them minus 16.
        const gutter = onLeft
          ? (centre?.x0 ?? width / 2) - Math.max(...column.map((n) => n.x1 ?? 0)) - 16
          : Math.min(...column.map((n) => n.x0 ?? width)) - (centre?.x1 ?? width / 2) - 16
        return {
          indexes: column.map((n) => (n as SankeyNodeDatum & { index: number }).index),
          items: column.map((n) => ({
            center: (n.y0! + n.y1!) / 2,
            lines: wrapLabelLines(n.name, gutter),
          })),
        }
      })
    }

    let height = baseHeight
    let layout = build(height)
    let columns = columnsFor(layout)
    // Room for the tallest label column, the top gutter and the bottom margin.
    const needed = Math.max(...columns.map((column) => columnLabelSpan(column.items))) + TOP_GUTTER + 20
    if (needed > height) {
      height = needed
      layout = build(height)
      columns = columnsFor(layout)
    }

    const labels = new Map<number, ColumnLabelPlacement>()
    for (const column of columns) {
      const placements = placeColumnLabels(column.items, LABEL_LINE_HEIGHT / 2 + 2, height - 4)
      column.indexes.forEach((index, i) => labels.set(index, placements[i]))
    }
    return { layout, height, labels }
  }, [rawNodes, rawLinks, width, baseHeight, hasData])

  const layout = chart?.layout ?? null
  const height = chart?.height ?? 0
  const labels = chart?.labels ?? NO_LABELS

  // Resolve the current hover into the exact set of links/nodes to keep lit.
  const { activeLinks, activeNodes } = useMemo(() => {
    const links = new Set<number>()
    const nodes = new Set<number>()
    if (layout && hover) {
      layout.links.forEach((lk, i) => {
        const s = lk.source as SankeyNodeDatum & { index: number }
        const tg = lk.target as SankeyNodeDatum & { index: number }
        let on = false
        if (hover.kind === 'node') on = s.index === hover.index || tg.index === hover.index
        else if (hover.kind === 'expenses') on = s.id === 'center' && tg.side === 'expense' && tg.id !== 'surplus'
        else if (hover.kind === 'investments') on = s.id === 'center' && tg.side === 'investment'
        else if (hover.kind === 'people') on = s.id === 'center' && tg.side === 'people'
        else if (hover.kind === 'surplus') on = tg.id === 'surplus'
        if (on) {
          links.add(i)
          nodes.add(s.index)
          nodes.add(tg.index)
        }
      })
    }
    return { activeLinks: links, activeNodes: nodes }
  }, [layout, hover])

  if (!hasData) {
    return (
      <p className="text-muted-foreground text-sm text-center py-16">{t('reports.noData')}</p>
    )
  }

  const linkPath = sankeyLinkHorizontal<SankeyNodeDatum, SankeyLinkDatum>()
  // Percentages are relative to total cash-flow throughput — the centre node's
  // value (d3-sankey sets it to the larger of its in/out sums).
  const total = layout?.nodes.find((n) => n.id === 'center')?.value ?? 0
  const fmtAmount = (v: number) =>
    privacyMode ? MASK : formatMoney(v, currency, locale, true)

  // The centre bar's outflow split: spent (red) vs invested (teal) vs paid
  // for others (violet) vs kept (green). Links attach top→bottom in node order
  // (expenses, investments, people, surplus), so stacking the bar's colours in that order lines up with where
  // the flows actually leave the hub.
  const outBy = (pred: (n: SankeyNodeDatum) => boolean) => layout
    ? layout.links
        .filter((l) => (l.source as SankeyNodeDatum).id === 'center' && pred(l.target as SankeyNodeDatum))
        .reduce((s, l) => s + l.value, 0)
    : 0
  const expenseOut = outBy((n) => n.side === 'expense' && n.id !== 'surplus')
  const investOut = outBy((n) => n.side === 'investment')
  const peopleOut = outBy((n) => n.side === 'people')
  const surplusOut = outBy((n) => n.id === 'surplus')

  /** The share of a flow that is forecast, 0 to 1. */
  const aheadShare = (node: SankeyNodeDatum & { value?: number }) =>
    node.forecast && node.value ? Math.min(node.forecast / node.value, 1) : 0
  const described = (node: SankeyNodeDatum & { value?: number }) =>
    aheadShare(node)
      ? `${fmtAmount(node.value ?? 0)}, ${t('reports.mapForecastPart', { amount: fmtAmount(node.forecast!) })}`
      : fmtAmount(node.value ?? 0)

  const open = (node: SankeyNodeDatum) => (onSelect && node.items ? () => onSelect(node.items!) : undefined)

  const linkDimmed = (i: number) => hover !== null && !activeLinks.has(i)
  const nodeDimmed = (idx: number) => hover !== null && !activeNodes.has(idx)

  return (
    // Until the width is known there is no chart: the box keeps the height it
    // will have at least, so the page does not shrink for that moment and send
    // a scrolled page back to the top.
    <div ref={containerRef} className="w-full privacy-sensitive" style={layout ? undefined : { minHeight: baseHeight }}>
      {layout && (
        <svg
          width={width}
          height={height}
          // As an image its nodes would be out of reach of a screen reader.
          role={onSelect ? 'group' : 'img'}
          aria-label={t('reports.flowChartAria')}
          onMouseLeave={() => setHover(null)}
        >
          <defs>
            {layout.links.map((link, i) => {
              const src = link.source as SankeyNodeDatum & { x1: number }
              const tgt = link.target as SankeyNodeDatum & { x0: number }
              return (
                <linearGradient
                  key={i}
                  id={`flow-grad-${i}`}
                  gradientUnits="userSpaceOnUse"
                  x1={src.x1}
                  x2={tgt.x0}
                >
                  <stop offset="0%" stopColor={src.color} />
                  <stop offset="100%" stopColor={tgt.color} />
                </linearGradient>
              )
            })}
            {/* What is forecast is the same colour, hatched, as in the card bills. */}
            <pattern id="flow-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="4" height="6" fill="var(--card)" fillOpacity={0.75} />
            </pattern>
          </defs>

          {/* Links — gradient from source colour to target colour */}
          <g fill="none">
            {layout.links.map((link, i) => {
              const dimmed = linkDimmed(i)
              const active = hover !== null && activeLinks.has(i)
              const target = link.target as SankeyNodeDatum
              const openLink = open(target.id === 'center' ? (link.source as SankeyNodeDatum) : target)
              const pct = total > 0 ? ((link.value / total) * 100).toFixed(1) : '0'
              const end = target.id === 'center' ? (link.source as SankeyNodeDatum) : target
              const ahead = aheadShare(end)
              const whole = Math.max(1.5, link.width ?? 1)
              // What is done above and what is forecast below, fainter: two
              // strokes side by side in the width of the flow.
              const strokes = [
                { part: 'done', share: 1 - ahead, shift: (-whole * ahead) / 2, opacity: dimmed ? 0.07 : active ? 0.6 : 0.4 },
                { part: 'forecast', share: ahead, shift: (whole * (1 - ahead)) / 2, opacity: dimmed ? 0.04 : active ? 0.3 : 0.18 },
              ].filter((stroke) => stroke.share > 0)
              return (
                <g
                  key={i}
                  style={{ cursor: openLink ? 'pointer' : undefined }}
                  onClick={openLink}
                >
                  <title>{`${end.name}: ${described(end)} (${pct}%)`}</title>
                  {strokes.map((stroke) => (
                    <path
                      key={stroke.part}
                      data-part={stroke.part}
                      d={linkPath(link) ?? undefined}
                      transform={ahead ? `translate(0 ${stroke.shift})` : undefined}
                      stroke={`url(#flow-grad-${i})`}
                      strokeOpacity={stroke.opacity}
                      strokeWidth={ahead ? whole * stroke.share : whole}
                      style={{ transition: 'stroke-opacity 0.2s ease' }}
                    />
                  ))}
                </g>
              )
            })}
          </g>

          {/* Nodes + always-on labels */}
          <g>
            {layout.nodes.map((node, i) => {
              const x0 = node.x0 ?? 0
              const x1 = node.x1 ?? 0
              const y0 = node.y0 ?? 0
              const y1 = node.y1 ?? 0
              const nodeHeight = Math.max(1, y1 - y0)
              const isCenter = node.id === 'center'
              const dimmed = nodeDimmed(i)
              const nodeWidthPx = Math.max(1, x1 - x0)

              // Centre bar is split into spent (red), invested (teal), paid for
              // others (violet) and kept (green) zones, each its own hover target so the cursor can
              // isolate ALL of that flow type at once. Label sits in the top
              // gutter. Segments are stacked in the same order the links leave
              // the hub (expenses, investments, people, surplus).
              if (isCenter) {
                const cx = (x0 + x1) / 2
                const out = expenseOut + investOut + peopleOut + surplusOut || 1
                const redH = nodeHeight * (expenseOut / out)
                const tealH = nodeHeight * (investOut / out)
                const violetH = nodeHeight * (peopleOut / out)
                const segments = [
                  { h: redH, fill: EXPENSE_COLOR, hover: { kind: 'expenses' } as Hover, title: t('reports.expenses'), val: expenseOut },
                  { h: tealH, fill: INVEST_COLOR, hover: { kind: 'investments' } as Hover, title: t('reports.investments'), val: investOut },
                  { h: violetH, fill: PEOPLE_COLOR, hover: { kind: 'people' } as Hover, title: t('reports.mapAdvancedTotal'), val: peopleOut },
                  { h: Math.max(0, nodeHeight - redH - tealH - violetH), fill: SURPLUS_COLOR, hover: { kind: 'surplus' } as Hover, title: t('reports.surplus'), val: surplusOut },
                ]
                let segY = y0
                return (
                  <g key={i} style={{ transition: 'opacity 0.2s ease', opacity: dimmed ? 0.4 : 1 }}>
                    {segments.filter((seg) => seg.val > 0).map((seg, si) => {
                      const yy = segY
                      segY += seg.h
                      return (
                        <rect
                          key={si}
                          x={x0} y={yy} width={nodeWidthPx} height={Math.max(1, seg.h)}
                          fill={seg.fill} rx={4}
                          style={{ cursor: 'pointer' }}
                          onMouseEnter={() => setHover(seg.hover)}
                        >
                          <title>{seg.title}: {fmtAmount(seg.val)}</title>
                        </rect>
                      )
                    })}
                    <text x={cx} y={10} textAnchor="middle" className="fill-foreground pointer-events-none" style={{ fontSize: 11, fontWeight: 600 }}>
                      {node.name}
                      <tspan x={cx} dy={13} className="fill-muted-foreground" style={{ fontSize: 10, fontFamily: 'var(--font-mono, monospace)', fontWeight: 400 }}>
                        {fmtAmount(node.value ?? 0)}
                      </tspan>
                    </text>
                  </g>
                )
              }

              const onLeft = x0 < width / 2
              const labelX = onLeft ? x1 + 8 : x0 - 8
              const label = labels.get(i)
              const labelLines = label?.lines ?? [node.name]
              const labelY = label?.y ?? (y0 + y1) / 2
              const openNode = open(node)
              // The whole label is the target, not only the thin bar, and it is
              // never lower than a finger needs unless a neighbour is closer.
              const labelTop = labelY - LABEL_LINE_HEIGHT / 2
              const labelBottom = labelTop + LABEL_LINE_HEIGHT * (labelLines.length + 1)
              const targetWidth = Math.min(width / 2 - 24, 190)
              return (
                <g
                  key={i}
                  style={{
                    transition: 'opacity 0.2s ease',
                    opacity: dimmed ? 0.35 : 1,
                    cursor: openNode ? 'pointer' : undefined,
                  }}
                  onMouseEnter={() => setHover({ kind: 'node', index: i })}
                  {...(openNode && {
                    role: 'button',
                    tabIndex: 0,
                    'aria-label': t('reports.mapOpenNode', { name: node.name, amount: described(node) }),
                    className: 'group/node outline-none',
                    onClick: openNode,
                    onFocus: () => setHover({ kind: 'node', index: i }),
                    onBlur: () => setHover(null),
                    onKeyDown: (e: KeyboardEvent) => {
                      if (e.key !== 'Enter' && e.key !== ' ') return
                      e.preventDefault()
                      openNode()
                    },
                  })}
                >
                  {openNode && (
                    <rect
                      x={onLeft ? x0 - 4 : x1 + 4 - targetWidth}
                      y={Math.min(y0, labelTop) - 3}
                      width={targetWidth}
                      height={Math.max(y1, labelBottom) - Math.min(y0, labelTop) + 6}
                      rx={6}
                      fill="transparent"
                      strokeWidth={2}
                      className="stroke-transparent group-focus-visible/node:stroke-ring"
                    />
                  )}
                  <rect x={x0} y={y0} width={Math.max(1, x1 - x0)} height={nodeHeight} fill={node.color} rx={3}>
                    <title>{`${node.name}: ${described(node)}`}</title>
                  </rect>
                  {aheadShare(node) > 0 && (
                    <rect
                      data-testid="flow-forecast"
                      x={x0}
                      y={y1 - nodeHeight * aheadShare(node)}
                      width={Math.max(1, x1 - x0)}
                      height={nodeHeight * aheadShare(node)}
                      fill="url(#flow-hatch)"
                      rx={3}
                      className="pointer-events-none"
                    />
                  )}
                  <text
                    x={labelX}
                    y={labelY}
                    textAnchor={onLeft ? 'start' : 'end'}
                    dominantBaseline="middle"
                    className="fill-foreground"
                    style={{ fontSize: 11, fontWeight: 500 }}
                  >
                    {labelLines.map((line, li) => (
                      <tspan key={li} x={labelX} dy={li === 0 ? 0 : LABEL_LINE_HEIGHT}>
                        {line}
                      </tspan>
                    ))}
                    <tspan
                      x={labelX}
                      dy={LABEL_LINE_HEIGHT}
                      className="fill-muted-foreground"
                      style={{ fontSize: 10, fontFamily: 'var(--font-mono, monospace)' }}
                    >
                      {fmtAmount(node.value ?? 0)}
                    </tspan>
                  </text>
                </g>
              )
            })}
          </g>
        </svg>
      )}

      {/* Accessible table fallback — also a non-visual summary of the flows.
          `sr-only` goes on a wrapper, never on the table: `overflow` does not
          apply to table boxes, so a clipped-looking table kept its cells at
          their natural width and made the whole page 504px wide on a 390px
          screen. */}
      <div className="sr-only">
        <table>
          <caption>{t('reports.flowChartAria')}</caption>
          <thead>
            <tr>
              <th>{t('reports.category')}</th>
              <th>{t('reports.amount')}</th>
            </tr>
          </thead>
          <tbody>
            {rawNodes
              .filter((n) => n.side !== 'center')
              .map((n, i) => {
                const idx = rawNodes.indexOf(n)
                const value = layout?.nodes[idx]?.value ?? 0
                return (
                  <tr key={i}>
                    <td>{n.name}</td>
                    <td>{described({ ...n, value })}</td>
                  </tr>
                )
              })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
