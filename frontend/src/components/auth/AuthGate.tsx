import { Loader2 } from "lucide-react";

import IpuLoader from "../common/IpuLoader";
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
      <div aria-busy="true" aria-label="Loading" className="boot" role="status">
        <img alt="" className="boot-mark" src="/ipu-logo.png" />
        <IpuLoader size="md" />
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
    <div className="auth">
      <main className="auth-side">
        <div className="auth-brand">
          <img alt="" src="/ipu-logo.png" />
          <span>
            <strong>Knowledge Hub</strong>
            <span>IPU Agent</span>
          </span>
        </div>

        <form className="auth-form" onSubmit={(event) => void handleSubmit(event)}>
          <h1>Sign in</h1>
          <p className="auth-sub">Use the account the administrator made for you.</p>

          <label className="field">
            <span>Username</span>
            <input
              autoComplete="username"
              autoFocus
              required
              value={username}
              onChange={(event) => setUsername(event.target.value)}
            />
          </label>

          <label className="field">
            <span>Password</span>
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

          <button className="btn primary block large" disabled={busy || !username.trim() || !password} type="submit">
            {busy ? <Loader2 aria-hidden="true" className="spin" size={16} /> : null}
            Sign in
          </button>

          <p className="auth-note">No account? Ask the administrator to make one for you.</p>
        </form>

        <p className="auth-foot">Guru Gobind Singh Indraprastha University</p>
      </main>

      <aside aria-label="About the campus" className="auth-show">
        <img
          alt="Main academic building of the Guru Gobind Singh Indraprastha University East Delhi Campus"
          className="auth-photo"
          decoding="async"
          sizes="(max-width: 980px) 100vw, 55vw"
          src="/east-delhi-campus-building.webp"
          srcSet="/east-delhi-campus-building-900.webp 900w, /east-delhi-campus-building.webp 1090w"
        />
        <div className="auth-show-inner">
          <p className="auth-campus">East Delhi Campus, Surajmal Vihar</p>
          <p className="auth-school">University School of Automation and Robotics</p>
          <p className="auth-uni">Guru Gobind Singh Indraprastha University</p>
        </div>
        <p className="auth-credit">
          Photo:{" "}
          <a
            href="https://www.shiksha.com/college/guru-gobind-singh-indraprastha-university-east-delhi-campus-surajmal-vihar-153415/gallery"
            rel="noreferrer"
            target="_blank"
          >
            Shiksha.com
          </a>
        </p>
      </aside>
    </div>
  );
}
