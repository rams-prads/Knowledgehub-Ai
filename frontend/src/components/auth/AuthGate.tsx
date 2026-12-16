import { Loader2 } from "lucide-react";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";

import { errorMessage, getBootstrap, signIn, signOut, signedOutEvent } from "../../services/api";
import { forgetCachedChats } from "../../services/chatCache";
import { clearStartup, publishStartup, publishUnreachable } from "../../services/startup";
import type { SessionInfo, UserRecord } from "../../types/api";
import { SessionContext } from "./session";
import type { SessionValue } from "./session";

type GateState =
  | { kind: "checking" }
  | { kind: "ready"; session: SessionInfo }
  // The server could not be reached even after several tries.
  | { kind: "unreachable" };

/** After this long away, coming back to the tab reloads the session, chats
 *  and library in one request. The server has most likely gone to sleep by
 *  then, and the lists may have changed in another tab or on another device. */
const RESUME_AFTER_MS = 60_000;

/** Before saying the server is down, the opening request is tried this many
 *  times in all (each try already retries a failed read three times). */
const OPEN_ATTEMPTS = 3;

/** How long the plain loading bar shows before the page explains the wait. */
const WAKING_NOTE_AFTER_MS = 2_500;

/** While the server cannot be reached, try again this often on our own. */
const UNREACHABLE_RETRY_MS = 15_000;

function wait(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

/**
 * Opens the app: one request for the session, server info, chats and
 * library (see services/startup.ts), with a sign-in screen when the server
 * has login on and nobody is signed in. With login off (the default for
 * local use) it is invisible.
 *
 * It also keeps the page in step with the server: coming back to the tab
 * after a while, or getting the network back, quietly reloads everything,
 * and an ended session leads back to the sign-in screen.
 */
export default function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<GateState>({ kind: "checking" });
  const [waking, setWaking] = useState(false);
  const stateRef = useRef(state);
  const inFlight = useRef<Promise<void> | null>(null);

  /** Ask the server for everything. Loud: show the loading screen while
   *  asking and the "can't reach" screen if it never answers. Quiet: keep the
   *  page as it is and only update it with what comes back. */
  const load = useCallback((loud: boolean): Promise<void> => {
    if (inFlight.current) return inFlight.current;

    const run = async () => {
      for (let attempt = 1; attempt <= (loud ? OPEN_ATTEMPTS : 1); attempt += 1) {
        try {
          const data = await getBootstrap();
          publishStartup(data);
          setState({ kind: "ready", session: data.session });
          return;
        } catch {
          if (attempt < (loud ? OPEN_ATTEMPTS : 1)) await wait(2_000);
        }
      }

      publishUnreachable();
      if (loud || stateRef.current.kind !== "ready") setState({ kind: "unreachable" });
    };

    inFlight.current = run().finally(() => {
      inFlight.current = null;
    });
    return inFlight.current;
  }, []);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  // Open the app.
  useEffect(() => {
    void load(true);
  }, [load]);

  // Explain a long wait instead of showing a bar that seems stuck.
  useEffect(() => {
    if (state.kind !== "checking") return;
    const timer = window.setTimeout(() => setWaking(true), WAKING_NOTE_AFTER_MS);
    return () => {
      window.clearTimeout(timer);
      setWaking(false);
    };
  }, [state.kind]);

  // While the server can't be reached, keep trying on our own.
  useEffect(() => {
    if (state.kind !== "unreachable") return;
    const timer = window.setInterval(() => void load(false), UNREACHABLE_RETRY_MS);
    return () => window.clearInterval(timer);
  }, [state.kind, load]);

  // Coming back to the tab, or back online: bring everything up to date.
  useEffect(() => {
    let hiddenAt = document.visibilityState === "hidden" ? Date.now() : 0;

    function onVisibility() {
      if (document.visibilityState === "hidden") {
        hiddenAt = Date.now();
        return;
      }
      const away = hiddenAt ? Date.now() - hiddenAt : 0;
      hiddenAt = 0;
      if (away >= RESUME_AFTER_MS || stateRef.current.kind === "unreachable") void load(false);
    }

    function onOnline() {
      void load(false);
    }

    // A page restored from the browser's back/forward cache keeps its old
    // lists; treat it like coming back to the tab.
    function onPageShow(event: PageTransitionEvent) {
      if (event.persisted) void load(false);
    }

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("online", onOnline);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("pageshow", onPageShow);
    };
  }, [load]);

  // The server said the session has ended: show the sign-in screen.
  useEffect(() => {
    function handleSignedOut() {
      setState((current) =>
        current.kind === "ready" && current.session.auth_enabled
          ? { kind: "ready", session: { auth_enabled: true, user: null } }
          : current,
      );
    }

    window.addEventListener(signedOutEvent, handleSignedOut);
    return () => window.removeEventListener(signedOutEvent, handleSignedOut);
  }, []);

  const handleSignedIn = useCallback(async (user: UserRecord) => {
    // Fetch the chats and library before opening the app, so it opens full
    // (the server is awake now, so this is quick).
    try {
      const data = await getBootstrap();
      publishStartup(data);
      setState({ kind: "ready", session: data.session.user ? data.session : { auth_enabled: true, user } });
    } catch {
      setState({ kind: "ready", session: { auth_enabled: true, user } });
    }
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
          // Nothing of this person's stays in the browser for the next one.
          forgetCachedChats();
          clearStartup();
          await load(true);
        }
      },
    };
  }, [state, load]);

  if (state.kind === "checking") {
    return (
      <div aria-busy="true" aria-label="Loading" className="boot" role="status">
        <img alt="" className="boot-mark" src="/ipu-logo.png" />
        <span aria-hidden="true" className="boot-bar" />
        <p className={`boot-note ${waking ? "is-shown" : ""}`}>
          Starting up. This takes a few seconds after a quiet spell.
        </p>
      </div>
    );
  }

  if (state.kind === "unreachable") {
    return <Unreachable onRetry={() => load(true)} />;
  }

  if (state.session.auth_enabled && !state.session.user) {
    return <SignInForm onSignedIn={handleSignedIn} />;
  }

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

function Unreachable({ onRetry }: { onRetry: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);

  return (
    <div className="boot" role="alert">
      <img alt="" className="boot-mark" src="/ipu-logo.png" />
      <div className="boot-problem">
        <h1>Can&rsquo;t reach Knowledge Hub</h1>
        <p>Check your internet connection. The page keeps trying on its own.</p>
      </div>
      <button
        className="btn primary"
        disabled={busy}
        type="button"
        onClick={() => {
          setBusy(true);
          void onRetry().finally(() => setBusy(false));
        }}
      >
        {busy ? <Loader2 aria-hidden="true" className="spin" size={16} /> : null}
        Try again
      </button>
    </div>
  );
}

interface SignInFormProps {
  onSignedIn: (user: UserRecord) => Promise<void>;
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
      await onSignedIn(await signIn(username.trim(), password));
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
