import { useEffect, useRef } from 'react'
import { curve, ribbon, type Point } from './ui'

const LINES = 11

/**
 * Lines from the selected value, across the edge of the panel, to its place on the page.
 * The ribbon stays right of the text on the page. From there a single line runs under the row.
 */
export function Thread({ id }: { id: string }) {
  const svg = useRef<SVGSVGElement>(null)

  useEffect(() => {
    const root = svg.current!
    const [rail, leader, ...lines] = root.querySelectorAll('path')
    const nodes = root.querySelectorAll('circle')
    let frame = 0
    let last = ''

    // The page and the list scroll and resize separately, so follow both on every frame.
    const follow = () => {
      frame = requestAnimationFrame(follow)
      const mark = document.querySelector('.mark.active')?.getBoundingClientRect()
      const value = document.getElementById(`value-${id}`)
      const page = document.querySelector('.page-scroll')?.getBoundingClientRect()
      const list = document.querySelector('.value-pane .scroll')?.getBoundingClientRect()
      const row = value?.closest('tr')?.getBoundingClientRect()
      if (!mark || !value || !page || !list || !row) return void (root.style.opacity = '0')

      const base = root.getBoundingClientRect()
      const right = value.closest('td')!.getBoundingClientRect().right
      const key = [mark.left, mark.top, mark.width, row.bottom, right, list.left, base.top, base.width].join()
      const middle = (mark.top + mark.bottom) / 2
      const visible = middle > page.top && middle < page.bottom && mark.right < page.right && row.bottom > list.top && row.bottom <= list.bottom + 1
      root.style.opacity = visible ? '1' : '0'
      if (key === last) return
      last = key

      const edgeOfText = Math.max(...[...document.querySelectorAll('.mark')].map((m) => m.getBoundingClientRect().right))
      const inside = edgeOfText - mark.right > 12
      // On a crooked scan the last cell of the same line item shows where the row has drifted to.
      const cells = [...value.closest('tr')!.querySelectorAll('.value')].flatMap((v) => document.querySelector(`.mark[data-id="${v.id.slice(6)}"]`) ?? [])
      const drift = (cells.at(-1)?.getBoundingClientRect().bottom ?? mark.bottom) + 4.5 - base.top
      const end: Point = [list.left - base.left, row.bottom - base.top - 0.5]
      const start: Point = [(inside ? edgeOfText : mark.right) - base.left + 5, inside ? drift : middle - base.top]
      const half = inside ? 0 : mark.height / 2 + 3
      const [dx, dy] = [end[0] - start[0], end[1] - start[1]]
      const length = Math.hypot(dx, dy)
      // Spread the lines across the direction of travel, first one way and then the other.
      const spread = Math.min(46, length * 0.24)
      const [sx, sy] = [(-dy / length) * spread, (dx / length) * spread]
      const edge = (side: 1 | -1): Point[] => [
        end,
        [end[0] - dx * 0.45 + side * sx, end[1] + side * sy],
        [start[0] + dx * 0.55 - side * sx, start[1] - side * sy],
        [start[0], start[1] + side * half],
      ]
      ribbon(edge(-1), edge(1), LINES).forEach((d, i) => lines[i]!.setAttribute('d', d))
      rail!.setAttribute('d', curve([end, end, [right - base.left, end[1]], [right - base.left, end[1]]]))
      const foot: Point = [mark.right - base.left + 4, mark.bottom + 4.5 - base.top]
      leader!.setAttribute('d', inside ? curve([start, start, foot, foot]) : '')
      for (const node of nodes) {
        node.setAttribute('cx', String(end[0]))
        node.setAttribute('cy', String(end[1]))
      }
    }
    follow()
    return () => cancelAnimationFrame(frame)
  }, [id])

  return (
    <svg ref={svg} className="thread" aria-hidden="true">
      <path className="rail" pathLength={1} />
      <path className="leader" pathLength={1} />
      {Array.from({ length: LINES }, (_, i) => (
        <path key={i} pathLength={1} />
      ))}
      <circle className="node" r="6" />
      <circle className="node-dot" r="2.25" />
    </svg>
  )
}
