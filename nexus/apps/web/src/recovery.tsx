import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, onSessionEnded } from "./api";
import type { PublicSession, Workspace } from "./api";
import { Appointments } from "./appointments";
import { CustomerWaitlist } from "./waitlist";
import { forget, readSaved, save } from "./saved";
import { IconTile } from "./ui";

type SavedRecovery = { purpose: "bookings" | "waitlist"; session: PublicSession };

export function savedRecovery(slug: string) {
  return readSaved<SavedRecovery>("recovery." + slug);
}

const recoveryPath = "/public/booking-recovery";

export function BookingRecovery({ workspace, onClose: close, purpose }: {
  workspace: Workspace; onClose: () => void; purpose: "bookings" | "waitlist";
}) {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const savedKey = "recovery." + workspace.slug;
  const [session, setSession] = useState<PublicSession | null>(() => {
    const saved = savedRecovery(workspace.slug);
    return saved?.purpose === purpose ? saved.session : null;
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const codeField = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (sent) codeField.current?.focus();
    else heading.current?.focus();
  }, [sent]);

  useEffect(() => {
    if (!session) return;
    save(savedKey, { purpose, session } satisfies SavedRecovery);
    return onSessionEnded(session.access_token, () => {
      forget(savedKey);
      setSession(null);
      setSent(false);
      setError("Your verified session has ended. Request a new code to continue.");
    });
  }, [savedKey, purpose, session]);

  function onClose() {
    forget(savedKey);
    close();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setError("");
    setBusy(true);
    try {
      if (sent) {
        const code = String(data.get("code")).trim();
        if (!/^[A-Za-z0-9_-]{43}$/.test(code)) throw new Error("Copy the full verification code from the email.");
        const verified = await api<PublicSession>(recoveryPath + "/verifications", undefined, {
          workspace: workspace.slug, code,
        });
        setSession(verified);
        setEmail("");
      } else {
        const address = String(data.get("email")).trim();
        await api(recoveryPath + "/requests", undefined, { workspace: workspace.slug, email: address });
        setEmail(address);
        setSent(true);
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Email verification could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  if (session && purpose === "waitlist") return <CustomerWaitlist session={session} onClose={onClose} />;

  if (session) return <div className="recovery-panel">
    <Appointments session={session} latest={null} onClose={onClose} />
  </div>;

  return <section className="panel recovery-panel" aria-labelledby="recovery-heading">
    <div className="section-head">
      <IconTile name="calendar" />
      <div><h2 id="recovery-heading" ref={heading} tabIndex={-1}>{sent ? "Check your email" : purpose === "waitlist" ? "Verify your email" : "Find your bookings"}</h2>
        <p>{sent ?
          <>Copy the verification code sent to <strong>{email}</strong>. It expires in 10 minutes.</> :
          purpose === "waitlist" ? "Verify the address where you want to receive waitlist offers." :
          "Enter the email address you used when booking."}</p>
      </div>
      <button type="button" disabled={busy} onClick={onClose}>Close</button>
    </div>
    <form className="recovery-form" onSubmit={submit}>
        {sent ? <label>Verification code
          <input name="code" ref={codeField} autoComplete="one-time-code" autoCapitalize="none" spellCheck={false}
            maxLength={60} required disabled={busy} />
        </label> : <label>Email address
          <input name="email" type="email" autoComplete="email" defaultValue={email} maxLength={254}
            required disabled={busy} />
        </label>}
        <div className="actions">
          <button className="primary" disabled={busy}>{sent ? "Verify email" : "Send verification code"}</button>
          {sent && <button type="button" disabled={busy} onClick={() => { setSent(false); setError(""); }}>
            Request another code
          </button>}
        </div>
        {busy && <p role="status" className="progress"><span aria-hidden="true" />
          {sent ? "Verifying…" : "Requesting code…"}</p>}
        {error && <p role="alert" className="error">{error}</p>}
    </form>
  </section>;
}
