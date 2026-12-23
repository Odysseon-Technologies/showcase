import { useEffect, useState, type MouseEvent, type ReactNode } from 'react'
import type { State } from './api'
import { STATE_LABEL } from './format'

export function go(path: string) {
  history.pushState(null, '', path)
  dispatchEvent(new PopStateEvent('popstate'))
}

type LinkProps = { to: string; children: ReactNode; className?: string; label?: string; current?: boolean }

export function Link({ to, children, className, label, current }: LinkProps) {
  const follow = (event: MouseEvent) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return
    event.preventDefault()
    go(to)
  }
  return (
    <a href={to} onClick={follow} className={className} aria-label={label} aria-current={current ? 'page' : undefined}>
      {children}
    </a>
  )
}

/** The ring and dot come from the company profile, where they mark a point on a route. */
export function Status({ state }: { state: State }) {
  return (
    <span className={`status ${state}`}>
      <svg viewBox="0 0 14 14" aria-hidden="true">
        <circle className="ring" cx="7" cy="7" r="5.75" />
        {state === 'needs_review' && <circle className="dot" cx="7" cy="7" r="2.25" />}
        {(state === 'ready_for_review' || state === 'approved') && <path d="M4.4 7.2 6.3 9 9.7 5.2" />}
        {state === 'awaiting_approval' && <path className="half" d="M7 3.5a3.5 3.5 0 0 0 0 7z" />}
        {state === 'rejected' && <path d="m4.9 4.9 4.2 4.2M9.1 4.9 4.9 9.1" />}
        {state === 'exported' && <path d="M4 7h5.4M7.3 4.8 9.6 7 7.3 9.2" />}
        {state === 'failed' && <path d="M3.2 10.8 10.8 3.2" />}
      </svg>
      {STATE_LABEL[state]}
    </span>
  )
}

export type Point = [number, number]

/**
 * Evenly spaced curves between two edges. Each edge is a start point followed by groups of
 * three Bezier points. The ribbon twists wherever the edges cross.
 */
export function ribbon(a: Point[], b: Point[], count: number): string[] {
  return Array.from({ length: count }, (_, i) => {
    const t = count === 1 ? 0.5 : i / (count - 1)
    return curve(a.map(([x, y], k) => [x + (b[k]![0] - x) * t, y + (b[k]![1] - y) * t]))
  })
}

export function curve([start, ...rest]: Point[]): string {
  const text = ([x, y]: Point) => `${x.toFixed(1)} ${y.toFixed(1)}`
  return `M${text(start!)}C${rest.map(text).join(' ')}`
}

export function useSize<T extends Element>() {
  const [element, ref] = useState<T | null>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  useEffect(() => {
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry!.target.getBoundingClientRect()
      setSize({ width, height })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [element])
  return [ref, size, element] as const
}
