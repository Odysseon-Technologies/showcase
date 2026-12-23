import type { Role } from "./api/types";

/** Mirrors ROLE_PERMISSIONS in apps/api/app/security.py. It only hides controls; the API makes the decision. */
const ALLOWED = {
  import_data: ["planner", "admin"],
  run_forecast: ["analyst", "planner", "admin"],
  edit_plan: ["planner", "admin"],
  approve_plan: ["approver", "admin"],
  export_plan: ["planner", "approver", "admin"],
  manage_settings: ["admin"],
} satisfies Record<string, Role[]>;

export function can(role: Role | undefined, action: keyof typeof ALLOWED): boolean {
  return role !== undefined && (ALLOWED[action] as Role[]).includes(role);
}
