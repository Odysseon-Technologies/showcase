import { useState } from "react";
import type { FormEvent } from "react";

import { apiPost } from "../api/client";
import { useAuth } from "../auth";
import { Badge, Button, Field, Panel } from "./ui";
import { useAction } from "../hooks/useAction";

interface SetupPayload {
  secret: string;
  qr: string;
}

interface ConfirmPayload {
  recovery_codes: string[];
}

export function SecondFactorSetup({ onDone }: { onDone: () => void | Promise<void> }) {
  const action = useAction();
  const [setup, setSetup] = useState<SetupPayload | null>(null);
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [copyLabel, setCopyLabel] = useState("Copy");

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") ?? "");
    await action.run(async () => {
      setSetup(await apiPost<SetupPayload>("/auth/second-factor/start", { password }));
    });
  }

  async function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const code = String(form.get("code") ?? "").trim();
    await action.run(async () => {
      const result = await apiPost<ConfirmPayload>("/auth/second-factor/confirm", { code });
      setRecoveryCodes(result.recovery_codes);
      setSetup(null);
      setCopyLabel("Copy");
    });
  }

  async function copyCodes(codes: string[]) {
    try {
      await navigator.clipboard.writeText(codes.join("\n"));
      setCopyLabel("Copied");
    } catch {
      setCopyLabel("Not copied: select the text");
    }
  }

  if (recoveryCodes) {
    return (
      <div className="stack">
        <p>Save these recovery codes now. They are shown once, and each code works once if you lose your app.</p>
        <ul className="codes" aria-label="Recovery codes">
          {recoveryCodes.map((code) => (
            <li key={code}>{code}</li>
          ))}
        </ul>
        {action.error ? (
          <div className="notice notice-err" role="alert">
            <p>{action.error}</p>
          </div>
        ) : null}
        <div className="toolbar">
          <Button variant="secondary" onClick={() => void copyCodes(recoveryCodes)}>
            {copyLabel}
          </Button>
          <Button disabled={action.busy} onClick={() => void action.run(async () => { await onDone(); setRecoveryCodes(null); })}>
            I have saved them
          </Button>
        </div>
      </div>
    );
  }

  if (setup) {
    return (
      <div className="stack">
        <img className="qr" src={setup.qr} alt="QR code for your authenticator app" width={192} height={192} />
        <p className="field-hint">
          Scan this code with your authenticator app, or enter this key by hand: <code className="secret">{setup.secret}</code>
        </p>
        <form key="confirm" className="toolbar" onSubmit={(event) => void confirm(event)} aria-label="Confirm two-step sign-in">
          <Field label="Code from your authenticator app">
            <input className="input" name="code" autoComplete="one-time-code" required />
          </Field>
          <Button type="submit" disabled={action.busy}>
            {action.busy ? "Confirming…" : "Confirm"}
          </Button>
        </form>
        {action.error ? (
          <div className="notice notice-err" role="alert">
            <p>{action.error}</p>
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <div className="stack">
      <form key="start" className="toolbar" onSubmit={(event) => void start(event)} aria-label="Start two-step sign-in">
        <Field label="Password">
          <input className="input" name="password" type="password" autoComplete="current-password" required />
        </Field>
        <Button type="submit" disabled={action.busy}>
          {action.busy ? "Starting…" : "Set up two-step sign-in"}
        </Button>
      </form>
      {action.error ? (
        <div className="notice notice-err" role="alert">
          <p>{action.error}</p>
        </div>
      ) : null}
    </div>
  );
}

export function SecondFactor() {
  const { me, reloadMe } = useAuth();
  const action = useAction();
  const [note, setNote] = useState<string | null>(null);

  async function turnOff(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    setNote(null);
    const done = await action.run(async () => {
      await apiPost("/auth/second-factor/off", {
        password: String(form.get("password") ?? ""),
        code: String(form.get("code") ?? "").trim(),
      });
      await reloadMe();
    });
    if (done) {
      element.reset();
      setNote("Two-step sign-in is off.");
    }
  }

  const enabled = me?.second_factor ?? false;

  return (
    <Panel title="Two-step sign-in" actions={enabled ? <Badge tone="ok">On</Badge> : undefined}>
      {enabled ? (
        <>
          <form className="toolbar" onSubmit={(event) => void turnOff(event)} aria-label="Turn off two-step sign-in">
            <Field label="Password">
              <input className="input" name="password" type="password" autoComplete="current-password" required />
            </Field>
            <Field label="Code from your authenticator app" hint="A recovery code works too.">
              <input className="input" name="code" autoComplete="one-time-code" required />
            </Field>
            <Button type="submit" variant="secondary" disabled={action.busy}>
              {action.busy ? "Turning off…" : "Turn off two-step sign-in"}
            </Button>
          </form>
          {action.error ? (
            <div className="notice notice-err" role="alert">
              <p>{action.error}</p>
            </div>
          ) : null}
        </>
      ) : (
        <SecondFactorSetup
          onDone={async () => {
            await reloadMe();
            setNote(null);
          }}
        />
      )}
      {note ? <p role="status">{note}</p> : null}
    </Panel>
  );
}
