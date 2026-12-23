import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { FormEvent, ReactNode } from "react";

import { ApiError, UNAUTHORIZED_EVENT, apiGet, apiPost } from "./api/client";
import type { LoginResponse, Me } from "./api/types";
import { AuthFrame } from "./components/AuthFrame";
import { Button, Field } from "./components/ui";

export interface Auth {
  me: Me | null;
  /** True until the first session check finishes. */
  checking: boolean;
  login: (email: string, password: string, tenantSlug: string, code?: string) => Promise<LoginResponse["status"]>;
  logout: () => Promise<void>;
  reloadMe: () => Promise<void>;
}

const AuthContext = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const signedOut = () => setMe(null);
    window.addEventListener(UNAUTHORIZED_EVENT, signedOut);
    apiGet<Me>("/auth/me", undefined, controller.signal)
      .then(setMe)
      .catch(() => undefined) // no session yet: the sign-in form is shown
      .finally(() => {
        if (!controller.signal.aborted) setChecking(false);
      });
    return () => {
      controller.abort();
      window.removeEventListener(UNAUTHORIZED_EVENT, signedOut);
    };
  }, []);

  const reloadMe = useCallback(async () => {
    setMe(await apiGet<Me>("/auth/me"));
  }, []);

  const login = useCallback(
    async (email: string, password: string, tenantSlug: string, code?: string): Promise<LoginResponse["status"]> => {
      const response = await apiPost<LoginResponse>("/auth/login", {
        email,
        password,
        tenant_slug: tenantSlug,
        ...(code ? { code } : {}),
      });
      if (response.status === "code_required") return "code_required";
      await reloadMe().catch(() => window.location.reload()); // the session exists and the code is used up: never ask again
      return "signed_in";
    },
    [reloadMe],
  );

  const logout = useCallback(async () => {
    await apiPost("/auth/logout");
    setMe(null);
  }, []);

  const value = useMemo(() => ({ me, checking, login, logout, reloadMe }), [me, checking, login, logout, reloadMe]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("useAuth must be used inside AuthProvider");
  return auth;
}

interface PendingLogin {
  email: string;
  password: string;
  tenantSlug: string;
}

export function LoginPage() {
  const { login } = useAuth();
  const [pending, setPending] = useState<PendingLogin | null>(null);
  const [draft, setDraft] = useState({ workspace: "", email: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [visible, setVisible] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name: string) => String(form.get(name) ?? "");
    setBusy(true);
    setError(null);
    try {
      if (pending) {
        const code = value("code").trim();
        if (!code) {
          setError("Enter the code.");
          return;
        }
        await login(pending.email, pending.password, pending.tenantSlug, code);
        return;
      }
      const tenantSlug = value("workspace").trim();
      const email = value("email").trim();
      const password = value("password");
      setDraft({ workspace: tenantSlug, email });
      const status = await login(email, password, tenantSlug);
      if (status === "code_required") {
        setPending({ email, password, tenantSlug });
      }
    } catch (cause) {
      const wrong = cause instanceof ApiError && cause.status === 401;
      setError(
        wrong
          ? pending
            ? "That code is not right."
            : "Those details do not match an account in that workspace."
          : cause instanceof Error
            ? cause.message
            : "Sign-in failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthFrame>
      <form
        key={pending ? "code" : "credentials"}
        className="login-card"
        onSubmit={(event) => void submit(event)}
        aria-labelledby="login-title"
      >
        <p className="eyebrow">Odysseon Technologies</p>
        <h1 id="login-title" tabIndex={-1}>Sign in to ATLAS</h1>
        {pending ? (
          <Field label="Code from your authenticator app" hint="A recovery code works too.">
            <input className="input" name="code" autoComplete="one-time-code" required autoFocus />
          </Field>
        ) : (
          <>
            <Field label="Workspace">
              <input className="input" name="workspace" autoComplete="organization" defaultValue={draft.workspace} required />
            </Field>
            <Field label="Email">
              <input className="input" name="email" type="email" autoComplete="username" defaultValue={draft.email} required />
            </Field>
            <Field label="Password">
              <input className="input" name="password" type={visible ? "text" : "password"} autoComplete="current-password" required />
            </Field>
            <label className="check">
              <input type="checkbox" checked={visible} onChange={(event) => setVisible(event.target.checked)} />
              Show what I type
            </label>
          </>
        )}
        {error ? (
          <p className="form-error" role="alert">
            {error}
          </p>
        ) : null}
        <div className="toolbar">
          <Button type="submit" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </Button>
          {pending ? (
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => {
                setPending(null);
                setError(null);
              }}
            >
              Back
            </Button>
          ) : null}
        </div>
      </form>
    </AuthFrame>
  );
}
