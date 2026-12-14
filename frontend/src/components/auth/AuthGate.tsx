import { Loader2, LockKeyhole } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent, ReactNode } from "react";

import { errorMessage, getSession, signIn, signOut, signedOutEvent } from "../../services/api";
import type { SessionInfo } from "../../types/api";
import { SessionContext } from "./session";
import type { SessionValue } from "./session";

type GateState =
  | { kind: "checking" }
  | { kind: "ready"; session: SessionInfo }
  // The server could not be reached; let the app show its own offline state.
  | { kind: "unknown" };

/**
 * Shows the sign-in screen when the server has login switched on and
 * nobody is signed in; otherwise renders the app. With login off (the
 * default for local use) it is invisible.
 */
export default function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<GateState>({ kind: "checking" });

  const load = useCallback(async () => {
    try {
      setState({ kind: "ready", session: await getSession() });
    } catch {
      setState({ kind: "unknown" });
    }
  }, []);

  useEffect(() => {
    let active = true;

    getSession()
      .then((session) => active && setState({ kind: "ready", session }))
      .catch(() => active && setState({ kind: "unknown" }));

    function handleSignedOut() {
      setState((current) =>
        current.kind === "ready" && current.session.auth_enabled
          ? { kind: "ready", session: { auth_enabled: true, user: null } }
          : current,
      );
    }

    window.addEventListener(signedOutEvent, handleSignedOut);
    return () => {
      active = false;
      window.removeEventListener(signedOutEvent, handleSignedOut);
    };
  }, []);

  const value = useMemo<SessionValue>(() => {
    const session = state.kind === "ready" ? state.session : null;
    const user = session?.user ?? null;

    return {
      authEnabled: Boolean(session?.auth_enabled),
      user,
      canManage: !session?.auth_enabled || user?.role === "admin",
      signOut: async () => {
        try {
          await signOut();
        } finally {
          await load();
        }
      },
    };
  }, [state, load]);

  if (state.kind === "checking") {
    return (
      <div aria-busy="true" aria-label="Loading" className="auth-screen is-loading" role="status">
        <img alt="" className="auth-loading-mark" src="/ipu-logo.png" />
      </div>
    );
  }

  if (state.kind === "ready" && state.session.auth_enabled && !state.session.user) {
    return (
      <SignInForm
        onSignedIn={(user) => setState({ kind: "ready", session: { auth_enabled: true, user } })}
      />
    );
  }

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

interface SignInFormProps {
  onSignedIn: (user: NonNullable<SessionInfo["user"]>) => void;
}

function SignInForm({ onSignedIn }: SignInFormProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(null);

    try {
      onSignedIn(await signIn(username.trim(), password));
    } catch (error) {
      setProblem(errorMessage(error, "Could not sign in."));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-screen">
      <div className="auth-card">
        <section className="auth-intro">
          <img alt="Guru Gobind Singh Indraprastha University" className="auth-logo" src="/ipu-logo.png" />
          <h1>KnowledgeHub AI</h1>
          <p>
            Search the university&apos;s rule books and get answers that quote the provision, with its section and page.
          </p>
          <blockquote>
            Every quote in an answer is checked word for word against the documents before you see it.
          </blockquote>
        </section>

        <form className="auth-form" onSubmit={(event) => void handleSubmit(event)}>
          <h2>Sign in</h2>

          <label>
            Username
            <input
              autoComplete="username"
              autoFocus
              required
              value={username}
              onChange={(event) => setUsername(event.target.value)}
            />
          </label>

          <label>
            Password
            <input
              autoComplete="current-password"
              required
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>

          {problem ? (
            <p className="auth-problem" role="alert">
              {problem}
            </p>
          ) : null}

          <button className="btn primary block" disabled={busy || !username.trim() || !password} type="submit">
            {busy ? <Loader2 className="spin" size={16} /> : <LockKeyhole aria-hidden="true" size={16} />}
            Sign in
          </button>

          <small>Accounts are made by the administrator. Ask them if you need one.</small>
        </form>
      </div>
    </div>
  );
}
