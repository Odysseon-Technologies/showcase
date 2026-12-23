import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";

import { apiPost } from "../api/client";
import { AuthFrame } from "../components/AuthFrame";
import { Button, Field } from "../components/ui";
import { useAction } from "../hooks/useAction";

interface LinkParams {
  workspace: string;
  token: string;
}

function readLink(): LinkParams {
  const raw = window.location.hash.startsWith("#") ? window.location.hash.slice(1) : window.location.hash;
  const params = new URLSearchParams(raw);
  return {
    workspace: params.get("workspace")?.trim() ?? "",
    token: params.get("token")?.trim() ?? "",
  };
}

export default function SetPassword() {
  const [link, setLink] = useState(readLink);
  const [note, setNote] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [visible, setVisible] = useState(false);
  const action = useAction();

  useEffect(() => {
    const hide = () => window.history.replaceState(null, "", window.location.pathname + window.location.search);
    const another = () => {
      if (!window.location.hash) return;
      setLink(readLink());
      setDone(false);
      hide();
    };
    if (window.location.hash) hide();
    window.addEventListener("hashchange", another); // a second link opened in the same tab
    return () => window.removeEventListener("hashchange", another);
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const next = String(form.get("next") ?? "");
    const repeat = String(form.get("repeat") ?? "");
    setNote(null);
    if (next.length < 12) {
      setNote("Use at least 12 characters.");
      return;
    }
    if (next !== repeat) {
      setNote("The two new passwords differ.");
      return;
    }
    const saved = await action.run(() =>
      apiPost("/auth/link", { tenant_slug: link.workspace, token: link.token, new_password: next }),
    );
    if (saved) setDone(true);
  }

  const incomplete = !link.token || !link.workspace;

  return (
    <AuthFrame>
      {incomplete ? (
        <div className="login-card">
          <p className="eyebrow">Odysseon Technologies</p>
          <h1>Set your password</h1>
          <p>This link is incomplete. Ask your workspace admin for a new one.</p>
          <Link className="btn btn-secondary" to="/">
            Back to sign in
          </Link>
        </div>
      ) : done ? (
        <div className="login-card">
          <p className="eyebrow">Odysseon Technologies</p>
          <h1>Password set</h1>
          <p role="status">Your password is set for {link.workspace}. You can sign in now.</p>
          <Link className="btn btn-primary" to="/">
            Sign in
          </Link>
        </div>
      ) : (
        <form className="login-card" onSubmit={(event) => void submit(event)} aria-labelledby="set-password-title">
          <p className="eyebrow">Odysseon Technologies</p>
          <h1 id="set-password-title">Set your password</h1>
          <p className="field-hint">Workspace: {link.workspace}</p>
          <Field label="New password (12 or more)">
            <input className="input" name="next" type={visible ? "text" : "password"} autoComplete="new-password" minLength={12} maxLength={256} required />
          </Field>
          <Field label="Repeat new password">
            <input className="input" name="repeat" type={visible ? "text" : "password"} autoComplete="new-password" minLength={12} maxLength={256} required />
          </Field>
          <label className="check">
            <input type="checkbox" checked={visible} onChange={(event) => setVisible(event.target.checked)} />
            Show what I type
          </label>
          {note || action.error ? (
            <p className="form-error" role="alert">
              {note ?? action.error}
            </p>
          ) : null}
          <Button type="submit" disabled={action.busy}>
            {action.busy ? "Saving…" : "Set password"}
          </Button>
        </form>
      )}
    </AuthFrame>
  );
}
