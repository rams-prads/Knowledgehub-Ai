import { Loader2, RotateCcw, ThumbsDown, ThumbsUp, Trash2, UserPlus } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";

import {
  changePassword,
  createUser,
  deleteUser,
  errorMessage,
  getAdminOverview,
  getFeedbackSummary,
  getInfo,
  getSettings,
  getUsers,
  resetSettings,
  saveSettings,
} from "../../services/api";
import type {
  AdminOverview,
  FeedbackSummary,
  ServerInfo,
  SettingField,
  SettingGroup,
  SettingValue,
  UserRecord,
  UserRole,
} from "../../types/api";

interface SettingsPanelProps {
  /** The signed-in administrator, or null when login is off. */
  user: UserRecord | null;
  authEnabled: boolean;
  /** Called with the server's new info after settings change. */
  onInfoChanged: (info: ServerInfo) => void;
}

const groups: Array<{ id: SettingGroup; title: string; text: string }> = [
  { id: "answers", title: "Answers", text: "Which AI model writes the answer, and how much of the conversation it remembers." },
  { id: "search", title: "Search", text: "How the rule books are searched before an answer is written." },
  { id: "documents", title: "Documents", text: "How new uploads are read and indexed." },
  { id: "accounts", title: "Accounts", text: "Who can sign in, and for how long." },
];

const dateFormat = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

function when(value: string | null): string {
  if (!value) return "Never";
  // The server sends UTC without a zone mark.
  const date = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
  return Number.isNaN(date.getTime()) ? "Unknown" : dateFormat.format(date);
}

function shown(field: SettingField, value: SettingValue): string {
  if (field.type === "bool") return value ? "On" : "Off";
  if (field.type === "choice") return field.choices?.find((choice) => choice.value === value)?.label ?? String(value);
  return field.unit ? `${value} ${field.unit}` : String(value);
}

export default function SettingsPanel({ user, authEnabled, onInfoChanged }: SettingsPanelProps) {
  const [fields, setFields] = useState<SettingField[] | null>(null);
  const [draft, setDraft] = useState<Record<string, SettingValue>>({});
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [feedback, setFeedback] = useState<FeedbackSummary | null>(null);

  const load = useCallback(async () => {
    setLoadError(null);
    try {
      const [settings, counts, ratings] = await Promise.all([
        getSettings(),
        getAdminOverview().catch(() => null),
        getFeedbackSummary().catch(() => null),
      ]);
      setFields(settings);
      setDraft({});
      setOverview(counts);
      setFeedback(ratings);
    } catch (error) {
      setLoadError(errorMessage(error, "The settings could not be loaded."));
    }
  }, []);

  useEffect(() => {
    // The page loads its data when it opens.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const pending = useMemo(
    () =>
      Object.entries(draft).filter(([key, value]) => fields?.find((field) => field.key === key)?.value !== value),
    [draft, fields],
  );

  async function afterChange(next: SettingField[], text: string) {
    setFields(next);
    setDraft({});
    setNotice({ tone: "ok", text });
    const info = await getInfo();
    if (info) onInfoChanged(info);
  }

  async function save() {
    if (!pending.length) return;
    setSaving(true);
    setNotice(null);
    try {
      const next = await saveSettings(Object.fromEntries(pending));
      await afterChange(next, pending.length === 1 ? "Setting saved. It applies to the next question." : "Settings saved. They apply to the next question.");
    } catch (error) {
      setNotice({ tone: "bad", text: errorMessage(error, "The settings could not be saved.") });
    } finally {
      setSaving(false);
    }
  }

  async function reset(keys?: string[]) {
    setSaving(true);
    setNotice(null);
    try {
      const next = await resetSettings(keys);
      await afterChange(next, keys ? "Back to the default." : "All settings are back to their defaults.");
    } catch (error) {
      setNotice({ tone: "bad", text: errorMessage(error, "The settings could not be reset.") });
    } finally {
      setSaving(false);
    }
  }

  const anyChanged = fields?.some((field) => field.changed) ?? false;

  return (
    <div className="library settings">
      <header className="library-head">
        <div className="library-title">
          <h1>Settings</h1>
          <p>Changes apply to everyone who uses Knowledge Hub, from their next question.</p>
        </div>
        {anyChanged ? (
          <button className="btn" disabled={saving} type="button" onClick={() => void reset()}>
            <RotateCcw aria-hidden="true" size={15} />
            Reset all
          </button>
        ) : null}
      </header>

      {overview ? <Overview overview={overview} /> : null}

      {loadError ? (
        <div className="settings-card settings-problem" role="alert">
          <p>{loadError}</p>
          <button className="btn small" type="button" onClick={() => void load()}>
            Try again
          </button>
        </div>
      ) : null}

      {!fields && !loadError ? (
        <div className="settings-loading" role="status">
          <Loader2 aria-hidden="true" className="spin" size={18} />
          Loading settings
        </div>
      ) : null}

      {fields
        ? groups.map((group) => {
            const own = fields.filter((field) => field.group === group.id);
            return (
              <section aria-labelledby={`settings-${group.id}`} className="settings-card" key={group.id}>
                <div className="settings-card-head">
                  <h2 id={`settings-${group.id}`}>{group.title}</h2>
                  <p>{group.text}</p>
                </div>
                {own.map((field) => (
                  <Field
                    disabled={saving}
                    field={field}
                    key={field.key}
                    value={field.key in draft ? draft[field.key] : field.value}
                    onChange={(value) => setDraft((current) => ({ ...current, [field.key]: value }))}
                    onReset={() => void reset([field.key])}
                  />
                ))}
                {group.id === "accounts" && authEnabled ? <Users me={user} /> : null}
                {group.id === "accounts" && user ? <Password /> : null}
              </section>
            );
          })
        : null}

      {feedback ? <Feedback summary={feedback} /> : null}

      {overview ? <Models overview={overview} /> : null}

      {pending.length || notice ? (
        <div className={`settings-bar ${pending.length ? "has-changes" : ""}`} role="status">
          {pending.length ? (
            <>
              <span>
                {pending.length === 1 ? "1 unsaved change" : `${pending.length} unsaved changes`}
              </span>
              <button className="btn ghost small" disabled={saving} type="button" onClick={() => setDraft({})}>
                Discard
              </button>
              <button className="btn primary small" disabled={saving} type="button" onClick={() => void save()}>
                {saving ? <Loader2 aria-hidden="true" className="spin" size={14} /> : null}
                Save changes
              </button>
            </>
          ) : notice ? (
            <>
              <span className={notice.tone === "bad" ? "is-bad" : "is-ok"}>{notice.text}</span>
              <button className="btn ghost small" type="button" onClick={() => setNotice(null)}>
                Dismiss
              </button>
            </>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

// ------------------------------------------------------------------ fields

interface FieldProps {
  field: SettingField;
  value: SettingValue;
  disabled: boolean;
  onChange: (value: SettingValue) => void;
  onReset: () => void;
}

function Field({ field, value, disabled, onChange, onReset }: FieldProps) {
  const id = `setting-${field.key}`;
  const [text, setText] = useState(String(value));
  const [typing, setTyping] = useState(false);

  let control;

  if (field.type === "bool") {
    control = (
      <button
        aria-checked={Boolean(value)}
        aria-labelledby={`${id}-label`}
        className="switch"
        disabled={disabled}
        id={id}
        role="switch"
        type="button"
        onClick={() => onChange(!value)}
      >
        <span aria-hidden="true" />
      </button>
    );
  } else if (field.type === "choice") {
    control = (
      <select
        aria-labelledby={`${id}-label`}
        className="settings-select"
        disabled={disabled}
        id={id}
        value={String(value)}
        onChange={(event) => onChange(event.target.value)}
      >
        {field.choices?.map((choice) => (
          <option key={choice.value} value={choice.value}>
            {choice.label}
          </option>
        ))}
      </select>
    );
  } else {
    const min = field.min ?? 0;
    const max = field.max ?? 100;
    const step = field.step ?? 1;
    const clamp = (next: number) => {
      const rounded = Math.round(next / step) * step;
      const fixed = field.type === "float" ? Number(rounded.toFixed(4)) : Math.round(rounded);
      return Math.min(max, Math.max(min, fixed));
    };
    const commit = (raw: string) => {
      setTyping(false);
      const parsed = Number(raw);
      if (raw.trim() === "" || Number.isNaN(parsed)) {
        setText(String(value));
        return;
      }
      const next = clamp(parsed);
      setText(String(next));
      onChange(next);
    };
    const current = Number(value);
    control = (
      <span className="stepper">
        <button
          aria-label={`Less ${field.label.toLowerCase()}`}
          disabled={disabled || current <= min}
          type="button"
          onClick={() => onChange(clamp(current - step))}
        >
          −
        </button>
        <input
          aria-labelledby={`${id}-label`}
          disabled={disabled}
          id={id}
          inputMode={field.type === "float" ? "decimal" : "numeric"}
          value={typing ? text : String(value)}
          onBlur={(event) => commit(event.target.value)}
          onChange={(event) => {
            setTyping(true);
            setText(event.target.value);
          }}
          onFocus={() => {
            setText(String(value));
            setTyping(true);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter") commit((event.target as HTMLInputElement).value);
          }}
        />
        <button
          aria-label={`More ${field.label.toLowerCase()}`}
          disabled={disabled || current >= max}
          type="button"
          onClick={() => onChange(clamp(current + step))}
        >
          +
        </button>
        {field.unit ? <span className="stepper-unit">{field.unit}</span> : null}
      </span>
    );
  }

  const edited = value !== field.value;

  return (
    <div className={`setting ${edited ? "is-edited" : ""}`}>
      <div className="setting-text">
        <label className="setting-label" htmlFor={field.type === "bool" ? undefined : id} id={`${id}-label`}>
          {field.label}
        </label>
        <p className="setting-help">{field.help}</p>
        {field.changed ? (
          <p className="setting-changed">
            Changed{field.updated_by ? ` by ${field.updated_by}` : ""} on {when(field.updated_at)}. Default:{" "}
            {shown(field, field.default)}.{" "}
            <button className="link-btn" disabled={disabled} type="button" onClick={onReset}>
              Use default
            </button>
          </p>
        ) : null}
      </div>
      <div className="setting-control">{control}</div>
    </div>
  );
}

// ---------------------------------------------------------------- overview

function Overview({ overview }: { overview: AdminOverview }) {
  const stats = [
    { label: "Documents ready", value: `${overview.documents_ready} of ${overview.documents}` },
    { label: "Sections indexed", value: overview.sections.toLocaleString() },
    { label: "Questions asked", value: overview.questions.toLocaleString() },
    { label: "Accounts", value: overview.users.toLocaleString() },
  ];

  return (
    <dl className="settings-stats">
      {stats.map((stat) => (
        <div key={stat.label}>
          <dt>{stat.label}</dt>
          <dd>{stat.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Models({ overview }: { overview: AdminOverview }) {
  const rows: Array<[string, string]> = [
    ["Main answer model", overview.models.gemini ?? "Not set up"],
    ["Second answer model", overview.models.groq ?? "Not set up"],
    ["Backup answer model", overview.models.gemini_lite ?? "Not set up"],
    ["Search model", overview.models.embedding],
    ["Re-ranking model", overview.models.reranker],
  ];

  return (
    <section aria-labelledby="settings-system" className="settings-card">
      <div className="settings-card-head">
        <h2 id="settings-system">System</h2>
        <p>Fixed on the server. Changing these needs a new deployment, and a new search model needs every document indexed again.</p>
      </div>
      <dl className="settings-facts">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

// ------------------------------------------------------------------- users

function Users({ me }: { me: UserRecord | null }) {
  const [users, setUsers] = useState<UserRecord[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ username: "", display_name: "", password: "", role: "viewer" as UserRole });

  const load = useCallback(async () => {
    try {
      setUsers(await getUsers());
    } catch (error) {
      setProblem(errorMessage(error, "The accounts could not be loaded."));
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function add(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      await createUser({
        username: form.username.trim(),
        password: form.password,
        role: form.role,
        display_name: form.display_name.trim() || null,
      });
      setForm({ username: "", display_name: "", password: "", role: "viewer" });
      setAdding(false);
      await load();
    } catch (error) {
      setProblem(errorMessage(error, "The account could not be added."));
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    setBusy(true);
    setProblem(null);
    try {
      await deleteUser(id);
      setConfirming(null);
      await load();
    } catch (error) {
      setProblem(errorMessage(error, "The account could not be removed."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="settings-sub">
      <div className="settings-sub-head">
        <h3>People who can sign in</h3>
        {adding ? null : (
          <button className="btn small" type="button" onClick={() => setAdding(true)}>
            <UserPlus aria-hidden="true" size={15} />
            Add account
          </button>
        )}
      </div>

      {problem ? <p className="doc-note is-bad">{problem}</p> : null}

      {adding ? (
        <form className="user-form" onSubmit={(event) => void add(event)}>
          <label>
            <span>Username</span>
            <input
              autoComplete="off"
              minLength={3}
              required
              value={form.username}
              onChange={(event) => setForm({ ...form, username: event.target.value })}
            />
          </label>
          <label>
            <span>Name shown</span>
            <input
              autoComplete="off"
              placeholder="Optional"
              value={form.display_name}
              onChange={(event) => setForm({ ...form, display_name: event.target.value })}
            />
          </label>
          <label>
            <span>Password</span>
            <input
              autoComplete="new-password"
              minLength={8}
              placeholder="At least 8 characters"
              required
              type="password"
              value={form.password}
              onChange={(event) => setForm({ ...form, password: event.target.value })}
            />
          </label>
          <label>
            <span>Role</span>
            <select
              className="settings-select"
              value={form.role}
              onChange={(event) => setForm({ ...form, role: event.target.value as UserRole })}
            >
              <option value="viewer">Viewer: asks questions</option>
              <option value="admin">Administrator: also manages documents and settings</option>
            </select>
          </label>
          <div className="user-form-actions">
            <button className="btn ghost small" type="button" onClick={() => setAdding(false)}>
              Cancel
            </button>
            <button className="btn primary small" disabled={busy} type="submit">
              Add account
            </button>
          </div>
        </form>
      ) : null}

      {users ? (
        <ul className="user-list">
          {users.map((account) => (
            <li key={account.id}>
              <span aria-hidden="true" className="avatar">
                {(account.display_name || account.username).slice(0, 1).toUpperCase()}
              </span>
              <span className="user-who">
                <strong>
                  {account.display_name || account.username}
                  {me?.id === account.id ? <span className="user-you">You</span> : null}
                </strong>
                <span>
                  {account.username} · {account.role === "admin" ? "Administrator" : "Viewer"} · Last signed in{" "}
                  {when(account.last_login_at)}
                </span>
              </span>
              {me?.id === account.id ? null : confirming === account.id ? (
                <span className="user-confirm" role="group" aria-label="Confirm removal">
                  <button className="danger" disabled={busy} type="button" onClick={() => void remove(account.id)}>
                    Remove
                  </button>
                  <button className="btn ghost small" type="button" onClick={() => setConfirming(null)}>
                    Keep
                  </button>
                </span>
              ) : (
                <button
                  aria-label={`Remove ${account.username}`}
                  className="icon-btn"
                  title="Remove account"
                  type="button"
                  onClick={() => setConfirming(account.id)}
                >
                  <Trash2 size={16} />
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : problem ? null : (
        <p className="setting-help">Loading accounts</p>
      )}
    </div>
  );
}

function Password() {
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (next !== again) {
      setMessage({ tone: "bad", text: "The two new passwords are different." });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      await changePassword(current, next);
      setCurrent("");
      setNext("");
      setAgain("");
      setOpen(false);
      setMessage({ tone: "ok", text: "Your password is changed." });
    } catch (error) {
      setMessage({ tone: "bad", text: errorMessage(error, "The password could not be changed.") });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="settings-sub">
      <div className="settings-sub-head">
        <h3>Your password</h3>
        {open ? null : (
          <button className="btn small" type="button" onClick={() => setOpen(true)}>
            Change password
          </button>
        )}
      </div>
      {message ? <p className={`doc-note ${message.tone === "bad" ? "is-bad" : "is-ok"}`}>{message.text}</p> : null}
      {open ? (
        <form className="user-form" onSubmit={(event) => void submit(event)}>
          <label>
            <span>Current password</span>
            <input autoComplete="current-password" required type="password" value={current} onChange={(event) => setCurrent(event.target.value)} />
          </label>
          <label>
            <span>New password</span>
            <input autoComplete="new-password" minLength={8} required type="password" value={next} onChange={(event) => setNext(event.target.value)} />
          </label>
          <label>
            <span>New password again</span>
            <input autoComplete="new-password" minLength={8} required type="password" value={again} onChange={(event) => setAgain(event.target.value)} />
          </label>
          <div className="user-form-actions">
            <button className="btn ghost small" type="button" onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button className="btn primary small" disabled={busy} type="submit">
              Change password
            </button>
          </div>
        </form>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- feedback

function Feedback({ summary }: { summary: FeedbackSummary }) {
  const total = summary.helpful + summary.not_helpful;

  return (
    <section aria-labelledby="settings-feedback" className="settings-card">
      <div className="settings-card-head">
        <h2 id="settings-feedback">Answer feedback</h2>
        <p>What people said about the answers. The ones marked not helpful show where the rule books or the settings need work.</p>
      </div>
      <div className="feedback-counts">
        <span className="is-ok">
          <ThumbsUp aria-hidden="true" size={15} />
          {summary.helpful} helpful
        </span>
        <span className="is-bad">
          <ThumbsDown aria-hidden="true" size={15} />
          {summary.not_helpful} not helpful
        </span>
        {total ? <span className="feedback-share">{Math.round((summary.helpful / total) * 100)}% helpful</span> : null}
      </div>
      {summary.recent_not_helpful.length ? (
        <ul className="feedback-list">
          {summary.recent_not_helpful.slice(0, 6).map((row) => (
            <li key={row.message_id}>
              <strong>{row.question || "Question not found"}</strong>
              {row.feedback ? <span>&ldquo;{row.feedback}&rdquo;</span> : null}
              <time dateTime={row.created_at}>{when(row.created_at)}</time>
            </li>
          ))}
        </ul>
      ) : (
        <p className="setting-help">No answer has been marked not helpful yet.</p>
      )}
    </section>
  );
}
