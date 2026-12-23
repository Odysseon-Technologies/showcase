import { useState } from "react";
import type { FormEvent } from "react";

import { apiPatch, apiPost, apiPut } from "../api/client";
import type { Role } from "../api/types";
import { useAuth } from "../auth";
import { useAction } from "../hooks/useAction";
import { useApi } from "../hooks/useApi";
import { useSignal } from "../signal";
import { Dialog } from "./Dialog";
import { Badge, Button, DataTable, Field, LoadState, Panel } from "./ui";
import type { BadgeTone, Column } from "./ui";

export interface BasicMember {
  user_id: number;
  email: string;
  role: Role;
}

export interface Member extends BasicMember {
  active: boolean;
  status: "active" | "invited" | "off";
  second_factor: boolean;
}

interface LinkResponse {
  user_id: number;
  link_path: string;
  expires_at: string;
}

const ROLES: readonly Role[] = ["planner", "approver", "analyst", "viewer", "admin"];

const STATUS_TONE: Record<Member["status"], BadgeTone> = {
  active: "ok",
  invited: "warn",
  off: "err",
};

const READ_ONLY_COLUMNS: Column<BasicMember>[] = [
  { key: "email", header: "Email" },
  { key: "role", header: "Role", cell: (member) => <Badge>{member.role}</Badge> },
];

function AdminMembers({
  secondFactorRequired,
  onRuleChanged,
}: {
  secondFactorRequired: boolean;
  onRuleChanged: () => void;
}) {
  const { me } = useAuth();
  const members = useApi<Member[]>("/members");
  const people = members.data?.filter((member) => member.active);
  useSignal(people?.filter((member) => member.second_factor).length, people?.length, "people use two-step sign-in");
  const action = useAction();
  const [shownLink, setShownLink] = useState<string | null>(null);
  const [copyLabel, setCopyLabel] = useState("Copy");
  const [confirm, setConfirm] = useState<{ kind: "reset" | "off"; member: Member } | null>(null);

  function showLink(linkPath: string) {
    setCopyLabel("Copy");
    setShownLink(window.location.origin + linkPath);
  }

  async function addMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    const email = String(form.get("email") ?? "").trim();
    const role = String(form.get("role") ?? "planner") as Role;
    await action.run(async () => {
      const created = await apiPost<LinkResponse>("/members", { email, role });
      element.reset();
      members.reload();
      showLink(created.link_path);
    });
  }

  async function toggleRequired(required: boolean) {
    await action.run(async () => {
      await apiPut("/members/second-factor-rule", { required });
      onRuleChanged();
    });
  }

  async function changeRole(member: Member, role: Role) {
    await action.run(async () => {
      await apiPatch<Member>(`/members/${member.user_id}`, { role });
      members.reload();
    });
  }

  async function setAccess(member: Member, active: boolean) {
    await action.run(async () => {
      await apiPatch<Member>(`/members/${member.user_id}`, { active });
      members.reload();
    });
  }

  async function createLink(member: Member) {
    await action.run(async () => {
      const created = await apiPost<LinkResponse>(`/members/${member.user_id}/link`);
      members.reload();
      showLink(created.link_path);
    });
  }

  async function runConfirm() {
    if (!confirm) return;
    const target = confirm;
    const done = await action.run(async () => {
      if (target.kind === "reset") {
        await apiPost(`/members/${target.member.user_id}/second-factor/reset`);
      } else {
        await apiPatch<Member>(`/members/${target.member.user_id}`, { active: false });
      }
      members.reload();
    });
    if (done) setConfirm(null);
  }

  async function copyLink(url: string) {
    try {
      await navigator.clipboard.writeText(url);
      setCopyLabel("Copied");
    } catch {
      setCopyLabel("Not copied: select the text");
    }
  }

  const columns: Column<Member>[] = [
    { key: "email", header: "Email" },
    {
      key: "role",
      header: "Role",
      cell: (member) =>
        member.user_id === me?.user_id ? (
          <Badge>{member.role}</Badge>
        ) : (
          <select
            className="input"
            aria-label={`Role for ${member.email}`}
            value={member.role}
            disabled={action.busy}
            onChange={(event) => void changeRole(member, event.target.value as Role)}
          >
            {ROLES.map((role) => (
              <option key={role} value={role}>
                {role}
              </option>
            ))}
          </select>
        ),
    },
    {
      key: "status",
      header: "Status",
      cell: (member) => <Badge tone={STATUS_TONE[member.status]}>{member.status}</Badge>,
    },
    {
      key: "second_factor",
      header: "Two-step",
      format: (enabled) => (enabled ? "Yes" : "No"),
    },
    {
      key: "user_id",
      header: "Actions",
      cell: (member) =>
        member.user_id === me?.user_id ? null : (
          <div className="row-actions">
            <Button variant="ghost" disabled={action.busy} onClick={() => void createLink(member)}>
              New password link
            </Button>
            <Button
              variant="ghost"
              disabled={action.busy || !member.second_factor}
              onClick={() => {
                action.clear();
                setConfirm({ kind: "reset", member });
              }}
            >
              Reset two-step
            </Button>
            <Button
              variant="ghost"
              disabled={action.busy}
              onClick={() => {
                action.clear();
                if (member.active) {
                  setConfirm({ kind: "off", member });
                } else {
                  void setAccess(member, true);
                }
              }}
            >
              {member.active ? "Turn off access" : "Turn on access"}
            </Button>
          </div>
        ),
    },
  ];

  return (
    <Panel title="Members">
      <label className="check">
        <input
          type="checkbox"
          checked={secondFactorRequired}
          disabled={action.busy}
          onChange={(event) => void toggleRequired(event.target.checked)}
        />
        <span>Everyone must use two-step sign-in</span>
      </label>

      <form className="toolbar" onSubmit={(event) => void addMember(event)} aria-label="Add person">
        <Field label="Email">
          <input className="input" name="email" type="email" required />
        </Field>
        <Field label="Role">
          <select className="input" name="role" defaultValue="planner">
            {ROLES.map((role) => (
              <option key={role} value={role}>
                {role}
              </option>
            ))}
          </select>
        </Field>
        <Button type="submit" disabled={action.busy}>
          Add person
        </Button>
      </form>

      {action.error && !confirm ? (
        <div className="notice notice-err" role="alert">
          <p>{action.error}</p>
        </div>
      ) : null}

      <LoadState loading={members.loading && !members.data} error={members.error} onRetry={members.reload} />
      {members.data ? (
        <DataTable label="Members of this workspace" columns={columns} data={members.data} rowKey={(member) => String(member.user_id)} />
      ) : null}

      {shownLink ? (
        <Dialog title="Password link" onClose={() => setShownLink(null)}>
          <div className="form">
            <p>This link works once, for 72 hours. ATLAS does not send it, so pass it on yourself.</p>
            <p>
              <code className="link-url">{shownLink}</code>
            </p>
            <div className="toolbar">
              <Button variant="secondary" onClick={() => void copyLink(shownLink)}>
                {copyLabel}
              </Button>
            </div>
          </div>
        </Dialog>
      ) : null}

      {confirm ? (
        <Dialog
          title={confirm.kind === "reset" ? "Reset two-step sign-in?" : "Turn off access?"}
          onClose={() => {
            action.clear();
            setConfirm(null);
          }}
        >
          <div className="form">
            <p>
              {confirm.kind === "reset"
                ? `Reset two-step sign-in for ${confirm.member.email}?`
                : `Turn off access for ${confirm.member.email}?`}
            </p>
            {action.error ? (
              <div className="notice notice-err" role="alert">
                <p>{action.error}</p>
              </div>
            ) : null}
            <div className="toolbar">
              <Button disabled={action.busy} onClick={() => void runConfirm()}>
                {confirm.kind === "reset" ? "Reset two-step" : "Turn off access"}
              </Button>
              <Button
                variant="secondary"
                disabled={action.busy}
                onClick={() => {
                  action.clear();
                  setConfirm(null);
                }}
              >
                Cancel
              </Button>
            </div>
          </div>
        </Dialog>
      ) : null}
    </Panel>
  );
}

export function Members({
  editable,
  members,
  secondFactorRequired,
  onRuleChanged,
}: {
  editable: boolean;
  members: BasicMember[];
  secondFactorRequired: boolean;
  onRuleChanged: () => void;
}) {
  if (editable) {
    return <AdminMembers secondFactorRequired={secondFactorRequired} onRuleChanged={onRuleChanged} />;
  }
  return (
    <Panel title="Members">
      <DataTable label="Members of this workspace" columns={READ_ONLY_COLUMNS} data={members} rowKey={(member) => String(member.user_id)} />
    </Panel>
  );
}
