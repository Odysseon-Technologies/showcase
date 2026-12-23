import { useLayoutEffect, useState } from 'react'
import type { State } from './api'
import { curve, useSize } from './ui'

type Props = { states: State[]; counts: Record<State, number>; selected: State | null; tabs: HTMLElement | null }

/**
 * The queue drawn as one bundle of lines that splits by status. Each status gets a share of the
 * lines equal to its share of the documents, and at least one, and they end above its tab.
 */
export function Flow({ states, counts, selected, tabs }: Props) {
  const [ref, { width: w, height: h }, svg] = useSize<SVGSVGElement>()
  const [ends, setEnds] = useState<Partial<Record<State, number>>>({})

  useLayoutEffect(() => {
    if (!tabs || !svg) return
    const measure = () => {
      const left = svg.getBoundingClientRect().left
      const next: Partial<Record<State, number>> = {}
      for (const tab of tabs.querySelectorAll<HTMLElement>('[data-state]'))
        next[tab.dataset.state as State] = tab.getBoundingClientRect().left - left + 6
      setEnds(next)
    }
    measure()
    const observer = new ResizeObserver(measure)
    for (const tab of tabs.children) observer.observe(tab)
    tabs.addEventListener('scroll', measure, { passive: true })
    return () => {
      observer.disconnect()
      tabs.removeEventListener('scroll', measure)
    }
  }, [tabs, svg, w, states.join()])

  const lines = share(states.map((s) => counts[s]), w < 640 ? 16 : 22).flatMap((n, i) =>
    Array.from({ length: n }, (_, k) => ({ state: states[i]!, v: n === 1 ? 0 : k / (n - 1) - 0.5 })),
  )
  // An empty queue still shows its route, in grey and leading nowhere.
  const drawn = lines.length > 0 ? lines : Array.from({ length: 22 }, (_, k) => ({ state: null, v: k / 21 - 0.5 }))

  // The lines stay in the lower part of the band, clear of the headline.
  const top = h - (w < 640 ? 100 : 231)
  const room = h - top
  return (
    <svg ref={ref} className="flow" aria-hidden="true">
      {w > 0 &&
        drawn.map(({ state, v }, i) => {
          const x = state ? ends[state] : 54
          if (x === undefined) return null
          const t = i / (drawn.length - 1)
          const u = t - 0.5
          const [pinch, level] = [w * 0.64, top + room * 0.73]
          return (
            <path
              key={i}
              pathLength={1}
              className={state === null || (selected && selected !== state) ? 'dim' : undefined}
              d={curve([
                [w + 20, top + room * 0.68 * t],
                [w * 0.86, top + room * (0.47 * t - 0.08)],
                [w * 0.78, level + room * (0.05 - 0.52 * u)],
                [pinch, level - room * 0.04 * u],
                [pinch - w * 0.16, level + room * (0.48 * u - 0.03)],
                [x + 24 - v * 50, top + room * (0.63 + 0.15 * v)],
                [x, h],
              ])}
            />
          )
        })}
      {states.map((state) => {
        const x = ends[state]
        if (x === undefined) return null
        return (
          <g key={state} className={selected && selected !== state ? 'end dim' : 'end'}>
            <circle className="node" cx={x} cy={h} r="6" />
            <circle className="node-dot" cx={x} cy={h} r="2.25" />
          </g>
        )
      })}
    </svg>
  )
}

/** Splits `lines` in proportion to the counts, by largest remainder, with at least one each. */
function share(counts: number[], lines: number): number[] {
  const total = counts.reduce((a, b) => a + b, 0)
  if (total === 0) return []
  const exact = counts.map((c) => (c / total) * lines)
  const result = exact.map((e) => Math.max(1, Math.floor(e)))
  const order = exact.map((e, i) => [e - Math.floor(e), i] as const).sort((a, b) => b[0] - a[0])
  for (const [, i] of order) if (result.reduce((a, b) => a + b, 0) < lines) result[i]!++
  return result
}
