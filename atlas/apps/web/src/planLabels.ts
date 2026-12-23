import type { Plan, PlanLine } from "./api/types";
import type { BadgeTone } from "./components/ui";

export const LINE_STATUS: Record<PlanLine["status"], { label: string; tone: BadgeTone }> = {
  order: { label: "Order", tone: "ok" },
  no_order: { label: "No order", tone: "neutral" },
  withheld: { label: "Withheld", tone: "err" },
};

export const PLAN_TONE: Record<Plan["status"], BadgeTone> = { draft: "warn", approved: "ok", superseded: "neutral" };
