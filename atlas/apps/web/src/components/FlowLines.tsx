import { useEffect, useMemo, useRef } from "react";

import { linesInOrder } from "../signal";

/**
 * The Odysseon linework: parallel cobalt lines that bend from one shape into the next.
 *
 * Every line is the same number of points in a box of 1 by 1, so any shape can turn into any other. It is
 * hidden from assistive technology, because the page says the same in words, and it stands still for people who ask for
 * less motion.
 */
type Shape = (line: number, along: number) => readonly [number, number];

const smooth = (t: number) => t * t * (3 - 2 * t);

const SHAPES = {
  /** One bundle that sweeps down and away. */
  river: (u, s) => [0.02 + 0.55 * u + (0.12 + 0.42 * u) * smooth(s), -0.05 + 1.1 * s],
  /** Closed loops round one centre, tilted. */
  orbit: (u, s) => {
    const a = s * 2 * Math.PI;
    const x = (0.06 + 0.36 * u) * Math.cos(a);
    const y = (0.09 + 0.62 * u) * Math.sin(a);
    return [0.62 + x * 0.88 + y * 0.28, 0.5 - x * 0.9 + y * 0.62];
  },
  /** Many starts, one destination. */
  converge: (u, s) => [-0.05 + 1.0 * s, 0.5 + (u - 0.5) * 1.5 * (1 - smooth(s)) + 0.16 * Math.sin(s * Math.PI) * (1 - s)],
  /** One start, a widening range. */
  fan: (u, s) => [-0.05 + 1.1 * s, 0.62 + (u - 0.5) * (0.05 + 1.35 * s * s) - 0.18 * Math.sin(s * Math.PI * 0.9)],
  /** Wide, narrow, wide again. */
  pinch: (u, s) => {
    const t = s - 0.5;
    return [0.55 + (u - 0.5) * Math.sqrt(0.012 + 3.2 * t * t) + 0.9 * t * t - 0.12 * t, -0.05 + 1.1 * s];
  },
  /** Level layers with a shared swell. */
  wave: (u, s) => [-0.05 + 1.1 * s, 0.12 + 0.76 * u + 0.13 * Math.sin(s * 5.4 + u * 1.5) * (0.4 + 0.6 * s)],
} satisfies Record<string, Shape>;

export type FlowShape = keyof typeof SHAPES;

/**
 * Where each shape lies when it is a gauge: [left, right, top, bottom] of the drawing. The header fades its lines behind the
 * heading and the buttons, and a line that nobody can see cannot count. Every line keeps a visible part at each width.
 */
const FITTED: Record<FlowShape, readonly [number, number, number, number]> = {
  river: [0.34, 0.98, 0, 1],
  orbit: [0.02, 1, 0.12, 1],
  converge: [0, 1, 0.3, 1],
  fan: [0, 1, 0.22, 1],
  pinch: [0.2, 1.02, 0, 1],
  wave: [0, 1, 0.36, 0.95],
};

const POINTS = 44;
const MORPH_MS = 1100;
const HOLD_MS = 7000;
const REACH = 0.16; // how far from the pointer the lines give way, as a share of the width

function trace(shape: FlowShape, lines: number, width: number, height: number, fitted: boolean): Float32Array {
  const [left, right, top, bottom] = fitted ? FITTED[shape] : [0, 1, 0, 1];
  const out = new Float32Array(lines * POINTS * 2);
  for (let i = 0; i < lines; i++) {
    for (let k = 0; k < POINTS; k++) {
      const [x, y] = SHAPES[shape](i / (lines - 1), k / (POINTS - 1));
      out[(i * POINTS + k) * 2] = (left + (right - left) * x) * width;
      out[(i * POINTS + k) * 2 + 1] = (top + (bottom - top) * y) * height;
    }
  }
  return out;
}

function pathOf(points: Float32Array, line: number): string {
  let d = "";
  for (let k = 0; k < POINTS; k++) {
    const at = (line * POINTS + k) * 2;
    d += `${k ? "L" : "M"}${points[at].toFixed(1)} ${points[at + 1].toFixed(1)}`;
  }
  return d;
}

const wantsMotion = () => typeof window.matchMedia === "function" && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export interface FlowLinesProps {
  /** One shape stands still. With several, the lines keep moving from one to the next until `paused`. */
  shapes: readonly FlowShape[];
  paused?: boolean;
  lines?: number;
  width?: number;
  height?: number;
  className?: string;
  /** The part of the lines that is in order, 0 to 1. Without it no line is marked. */
  share?: number;
  /** Stretches the drawing over its box and keeps every line in view. For a gauge. */
  fitted?: boolean;
}

export function FlowLines({ shapes, paused = false, lines = 20, width = 800, height = 240, className, share, fitted = false }: FlowLinesProps) {
  const svg = useRef<SVGSVGElement>(null);
  /** Where the lines are now, without the pointer's effect. Survives a change of shape, so the next one starts here. */
  const now = useRef<Float32Array | null>(null);
  const key = shapes.join(" ");
  const first = useMemo(() => {
    const points = trace(key.split(" ")[0] as FlowShape, lines, width, height, fitted);
    return Array.from({ length: lines }, (_, i) => pathOf(points, i));
    // The first drawing only: later shapes are drawn by the effect below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const element = svg.current;
    if (!element) return;
    const paths = [...element.querySelectorAll("path")];
    const names = key.split(" ") as FlowShape[];
    const targets = names.map((name) => trace(name, lines, width, height, fitted));
    const ambient = targets.length > 1;
    const shown = new Float32Array(targets[0].length);
    const base = now.current ?? targets[0].slice();
    now.current = base;
    let from = base.slice();
    let step = 0;
    let started = performance.now();
    let frame = 0;
    const pointer = { x: 0, y: 0, force: 0, goal: 0 };

    const draw = (time: number) => {
      frame = 0;
      const t = Math.min(1, (time - started) / MORPH_MS / (ambient ? 3 : 1));
      const eased = smooth(t);
      const target = targets[step];
      pointer.force += (pointer.goal - pointer.force) * 0.12;
      const reach = REACH * width;
      for (let i = 0; i < base.length; i += 2) {
        base[i] = from[i] + (target[i] - from[i]) * eased;
        base[i + 1] = from[i + 1] + (target[i + 1] - from[i + 1]) * eased;
        const drift = ambient ? Math.sin(time * 0.0006 + base[i] * 0.008 + base[i + 1] * 0.004) * height * 0.012 : 0;
        const dx = base[i] - pointer.x;
        const dy = base[i + 1] - pointer.y;
        const push = pointer.force * Math.exp(-(dx * dx + dy * dy) / (reach * reach)) * 0.35;
        shown[i] = base[i] + dx * push;
        shown[i + 1] = base[i + 1] + dy * push + drift;
      }
      paths.forEach((path, line) => path.setAttribute("d", pathOf(shown, line)));
      if (ambient && time - started > MORPH_MS * 3 + HOLD_MS) {
        from = base.slice();
        step = (step + 1) % targets.length;
        started = time;
      }
      if (ambient || t < 1 || Math.abs(pointer.goal - pointer.force) > 0.005) frame = requestAnimationFrame(draw);
    };
    const wake = () => {
      if (!frame) frame = requestAnimationFrame(draw);
    };

    if (!wantsMotion()) {
      base.set(targets[0]);
      paths.forEach((path, line) => path.setAttribute("d", pathOf(base, line)));
      return;
    }
    if (paused) return;

    const area = element.parentElement;
    const move = (event: PointerEvent) => {
      const matrix = element.getScreenCTM();
      if (!matrix) return;
      const at = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
      Object.assign(pointer, { x: at.x, y: at.y, goal: 1 });
      wake();
    };
    const leave = () => {
      pointer.goal = 0;
      wake();
    };
    area?.addEventListener("pointermove", move);
    area?.addEventListener("pointerleave", leave);
    wake();
    return () => {
      cancelAnimationFrame(frame);
      area?.removeEventListener("pointermove", move);
      area?.removeEventListener("pointerleave", leave);
    };
  }, [key, paused, lines, width, height, fitted]);

  return (
    <svg ref={svg} className={className ? `flow ${className}` : "flow"} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio={fitted ? "none" : "xMaxYMid slice"} aria-hidden="true">
      {first.map((d, i) => (
        <path key={i} d={d} className={share !== undefined && i >= linesInOrder(share, lines) ? "flow-work" : undefined} style={{ transitionDelay: `${i * 25}ms` }} />
      ))}
    </svg>
  );
}
