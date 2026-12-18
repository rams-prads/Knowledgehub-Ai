import {
  ChevronDown,
  FileText,
  LayoutGrid,
  Loader2,
  MessageSquareText,
  RotateCcw,
  ScanSearch,
  Search,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  UserPlus,
  Users as UsersIcon,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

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
  /** Closes the Settings window. */
  onClose: () => void;
}

type SectionId = "overview" | "answers" | "search" | "documents" | "accounts" | "feedback";

const sections: Array<{ id: SectionId; title: string; text?: string; icon: LucideIcon }> = [
  { id: "overview", title: "Overview", icon: LayoutGrid },
  {
    id: "answers",
    title: "Answers",
    text: "Which AI model writes the answer, and how much of the conversation it remembers.",
    icon: MessageSquareText,
  },
  { id: "search", title: "Search", text: "How the rule books are searched before an answer is written.", icon: ScanSearch },
  { id: "documents", title: "Documents", text: "How new uploads are read and indexed.", icon: FileText },
  { id: "accounts", title: "Accounts", text: "Who can sign in, and for how long.", icon: UsersIcon },
  {
    id: "feedback",
    title: "Feedback",
    text: "What people said about the answers. The ones marked not helpful show where the rule books or the settings need work.",
    icon: ThumbsUp,
  },
];

/** Sub-headings inside a section, by setting key. */
const subheads: Record<string, string> = {
  TOP_K: "Passages read",
  DISPUTE_TOP_K: "Passages read",
  NEIGHBOR_CHUNKS: "Passages read",
  RERANKER_ENABLED: "Ranking",
  RERANK_MIN_SCORE: "Ranking",
  QUERY_REWRITE_ENABLED: "Question rewriting",
  MULTI_QUERY_COUNT: "Question rewriting",
  SESSION_HOURS: "Sign-in",
};

/** The order rows appear in, where it differs from the server's. */
const order = [
  "ANSWER_CHAIN",
  "GEMINI_THINKING_LEVEL",
  "HISTORY_MESSAGES",
  "TOP_K",
  "DISPUTE_TOP_K",
  "NEIGHBOR_CHUNKS",
  "RERANKER_ENABLED",
  "RERANK_MIN_SCORE",
  "QUERY_REWRITE_ENABLED",
  "MULTI_QUERY_COUNT",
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

/** "Low (faster)" reads as "Low" on a pill; "Model default" as "Default". */
function pillLabel(label: string): string {
  return label.replace(/\s*\(.*\)$/, "").replace(/^Model default$/, "Default");
}

interface Row {
  id: string;
  section: SectionId;
  sub?: string;
  /** Words the search box matches. */
  words: string;
  node: ReactNode;
}

export default function SettingsPanel({ user, authEnabled, onInfoChanged, onClose }: SettingsPanelProps) {
  const [fields, setFields] = useState<SettingField[] | null>(null);
  const [draft, setDraft] = useState<Record<string, SettingValue>>({});
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [feedback, setFeedback] = useState<FeedbackSummary | null>(null);
  const [active, setActive] = useState<SectionId>("overview");
  const [query, setQuery] = useState("");
  const paneRef = useRef<HTMLDivElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);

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
    // The window loads its data when it opens.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  useEffect(() => {
    dialogRef.current?.focus();
  }, []);

  const pending = useMemo(
    () =>
      Object.entries(draft).filter(([key, value]) => fields?.find((field) => field.key === key)?.value !== value),
    [draft, fields],
  );

  const close = useCallback(() => {
    if (pending.length) {
      setNotice({ tone: "bad", text: "Save or discard your changes first." });
      return;
    }
    onClose();
  }, [pending.length, onClose]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") close();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);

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

  function pick(id: SectionId) {
    setActive(id);
    setQuery("");
    paneRef.current?.scrollTo?.({ top: 0 });
  }

  const anyChanged = fields?.some((field) => field.changed) ?? false;
  const sectionTitle = (id: SectionId) => sections.find((section) => section.id === id)?.title ?? "";

  // Every row of every section, so the search box can look across all of them.
  const rows: Row[] = [];

  if (overview) {
    rows.push({
      id: "stats",
      section: "overview",
      words: "overview documents ready sections indexed questions asked accounts",
      node: <Overview overview={overview} />,
    });
  }

  if (anyChanged) {
    rows.push({
      id: "reset-all",
      section: "overview",
      words: "reset all defaults",
      node: (
        <div className="sd-row">
          <div className="sd-row-text">
            <span className="sd-row-label">Defaults</span>
            <p className="sd-row-help">Put every setting back to how it was first set up.</p>
          </div>
          <div className="sd-row-control">
            <button className="sd-btn" disabled={saving} type="button" onClick={() => void reset()}>
              <RotateCcw aria-hidden="true" size={14} />
              Reset all
            </button>
          </div>
        </div>
      ),
    });
  }

  if (overview) {
    const facts: Array<[string, string]> = [
      ["Main answer model", overview.models.gemini ?? "Not set up"],
      ["Second answer model", overview.models.groq ?? "Not set up"],
      ["Backup answer model", overview.models.gemini_lite ?? "Not set up"],
      ["Search model", overview.models.embedding],
      ["Re-ranking model", overview.models.reranker],
    ];
    facts.forEach(([label, value]) =>
      rows.push({
        id: `fact-${label}`,
        section: "overview",
        sub: "System",
        words: `system model ${label} ${value}`,
        node: (
          <div className="sd-row is-fact">
            <span className="sd-row-label">{label}</span>
            <span className="sd-fact">{value}</span>
          </div>
        ),
      }),
    );
  }

  if (fields) {
    const sorted = [...fields].sort((a, b) => {
      const ai = order.indexOf(a.key);
      const bi = order.indexOf(b.key);
      return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi);
    });
    sorted.forEach((field) =>
      rows.push({
        id: field.key,
        section: field.group,
        sub: subheads[field.key],
        words: `${field.label} ${field.help} ${field.group} ${subheads[field.key] ?? ""}`,
        node: (
          <Field
            disabled={saving}
            field={field}
            value={field.key in draft ? draft[field.key] : field.value}
            onChange={(value) => setDraft((current) => ({ ...current, [field.key]: value }))}
            onReset={() => void reset([field.key])}
          />
        ),
      }),
    );
  }

  if (authEnabled) {
    rows.push({
      id: "users",
      section: "accounts",
      sub: "People who can sign in",
      words: "people accounts users add account remove viewer administrator sign in",
      node: <Users me={user} />,
    });
  }

  if (user) {
    rows.push({
      id: "password",
      section: "accounts",
      sub: "Your account",
      words: "password change your account",
      node: <Password />,
    });
  }

  if (feedback) {
    rows.push({
      id: "feedback",
      section: "feedback",
      words: "feedback helpful not helpful answers ratings",
      node: <Feedback summary={feedback} />,
    });
  }

  const needle = query.trim().toLowerCase();
  const searching = needle.length > 0;
  const visible = searching
    ? rows.filter((row) => `${row.words} ${sectionTitle(row.section)}`.toLowerCase().includes(needle))
    : rows.filter((row) => row.section === active);

  // Group the rows into blocks under their section (when searching) and sub-heading.
  const blocks: Array<{ key: string; section?: SectionId; sub?: string; rows: Row[] }> = [];
  visible.forEach((row) => {
    const last = blocks[blocks.length - 1];
    const section = searching ? row.section : undefined;
    if (last && last.section === section && last.sub === row.sub) {
      last.rows.push(row);
    } else {
      blocks.push({ key: `${row.section}-${row.sub ?? ""}-${blocks.length}`, section, sub: row.sub, rows: [row] });
    }
  });

  const current = sections.find((section) => section.id === active)!;
  const notHelpful = feedback?.not_helpful ?? 0;

  return (
    <div className="sd-scrim" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && close()}>
      <div
        aria-labelledby="sd-title"
        aria-modal="true"
        className="sd"
        ref={dialogRef}
        role="dialog"
        tabIndex={-1}
      >
        <header className="sd-head">
          <h1 id="sd-title">Settings</h1>
          <button aria-label="Close settings" className="icon-btn" title="Close" type="button" onClick={close}>
            <X size={19} />
          </button>
        </header>

        <div className="sd-body">
          <nav aria-label="Settings sections" className="sd-nav">
            <label className="sd-search">
              <Search aria-hidden="true" size={16} />
              <input
                aria-label="Search settings"
                placeholder="Search"
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            <ul>
              {sections.map((section) => {
                const Icon = section.icon;
                const isActive = !searching && section.id === active;
                return (
                  <li key={section.id}>
                    <button
                      aria-current={isActive ? "page" : undefined}
                      className={`sd-link ${isActive ? "is-active" : ""}`}
                      type="button"
                      onClick={() => pick(section.id)}
                    >
                      <Icon aria-hidden="true" size={17} />
                      <span>{section.title}</span>
                      {section.id === "feedback" && notHelpful ? (
                        <span className="sd-count" title={`${notHelpful} marked not helpful`}>
                          {notHelpful}
                        </span>
                      ) : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          </nav>

          <div className="sd-pane" ref={paneRef}>
            <div className="sd-content">
              {searching ? (
                <h2 className="sd-title">Results for &ldquo;{query.trim()}&rdquo;</h2>
              ) : (
                <>
                  <h2 className="sd-title">{current.title}</h2>
                  {current.text ? <p className="sd-intro">{current.text}</p> : null}
                  {current.id === "overview" ? (
                    <p className="sd-intro">Changes here apply to everyone who uses Knowledge Hub, from their next question.</p>
                  ) : null}
                </>
              )}

              {loadError ? (
                <div className="sd-problem" role="alert">
                  <p>{loadError}</p>
                  <button className="sd-btn" type="button" onClick={() => void load()}>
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

              {fields && searching && !visible.length ? (
                <p className="sd-empty">No setting matches that search.</p>
              ) : null}

              {blocks.map((block, index) => {
                const previous = blocks[index - 1];
                const newSection = block.section && block.section !== previous?.section;
                return (
                  <section className="sd-block" key={block.key}>
                    {newSection ? <h3 className="sd-result-head">{sectionTitle(block.section!)}</h3> : null}
                    {block.sub ? <h3 className="sd-sub">{block.sub}</h3> : null}
                    {block.rows.map((row) => (
                      <div className="sd-item" key={row.id}>
                        {row.node}
                      </div>
                    ))}
                  </section>
                );
              })}
            </div>

            {pending.length || notice ? (
              <div className="settings-bar" role="status">
                {pending.length ? (
                  <>
                    <span className={notice?.tone === "bad" ? "is-bad" : undefined}>
                      {notice?.tone === "bad"
                        ? notice.text
                        : pending.length === 1
                          ? "1 unsaved change"
                          : `${pending.length} unsaved changes`}
                    </span>
                    <button
                      className="btn ghost small"
                      disabled={saving}
                      type="button"
                      onClick={() => {
                        setDraft({});
                        setNotice(null);
                      }}
                    >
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
        </div>
      </div>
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

function Segmented({
  label,
  options,
  value,
  disabled,
  onChange,
}: {
  label: string;
  options: Array<{ value: SettingValue; label: string }>;
  value: SettingValue;
  disabled: boolean;
  onChange: (value: SettingValue) => void;
}) {
  return (
    <span aria-label={label} className="sd-seg" role="radiogroup">
      {options.map((option) => (
        <button
          aria-checked={option.value === value}
          disabled={disabled}
          key={String(option.value)}
          role="radio"
          type="button"
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </span>
  );
}

function Field({ field, value, disabled, onChange, onReset }: FieldProps) {
  const id = `setting-${field.key}`;
  const [text, setText] = useState(String(value));
  const [typing, setTyping] = useState(false);

  let control;

  const pills = field.choices?.map((choice) => ({ value: choice.value, label: pillLabel(choice.label) }));
  const usePills = field.type === "choice" && pills && pills.length <= 4 && pills.every((pill) => pill.label.length <= 10);

  if (field.type === "bool") {
    control = (
      <Segmented
        disabled={disabled}
        label={field.label}
        options={[
          { value: true, label: "On" },
          { value: false, label: "Off" },
        ]}
        value={Boolean(value)}
        onChange={onChange}
      />
    );
  } else if (usePills) {
    control = <Segmented disabled={disabled} label={field.label} options={pills!} value={String(value)} onChange={onChange} />;
  } else if (field.type === "choice") {
    control = (
      <span className="sd-select">
        <select
          aria-labelledby={`${id}-label`}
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
        <ChevronDown aria-hidden="true" size={16} />
      </span>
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
      <span className="sd-stepper-wrap">
        <span className="sd-stepper">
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
        </span>
        {field.unit ? <span className="sd-unit">{field.unit}</span> : null}
      </span>
    );
  }

  const edited = value !== field.value;

  return (
    <div className={`sd-row ${edited ? "is-edited" : ""}`}>
      <div className="sd-row-text">
        <label className="sd-row-label" htmlFor={field.type === "bool" || usePills ? undefined : id} id={`${id}-label`}>
          {field.label}
        </label>
        <p className="sd-row-help">{field.help}</p>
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
      <div className="sd-row-control">{control}</div>
    </div>
  );
}

// ---------------------------------------------------------------- overview

function Overview({ overview }: { overview: AdminOverview }) {
  const stats = [
    { label: "Documents ready", value: `${overview.documents_ready} of ${overview.documents}` },
    { label: "Sections indexed", value: overview.sections.toLocaleString("en-IN") },
    { label: "Questions asked", value: overview.questions.toLocaleString("en-IN") },
    { label: "Accounts", value: overview.users.toLocaleString("en-IN") },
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
    <div className="sd-users">
      <div className="sd-row">
        <div className="sd-row-text">
          <span className="sd-row-label">Accounts</span>
          <p className="sd-row-help">Viewers ask questions. Administrators also manage documents and settings.</p>
        </div>
        <div className="sd-row-control">
          {adding ? null : (
            <button className="sd-btn" type="button" onClick={() => setAdding(true)}>
              <UserPlus aria-hidden="true" size={14} />
              Add account
            </button>
          )}
        </div>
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
        <p className="sd-row-help">Loading accounts</p>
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
    <div className="sd-password">
      <div className="sd-row">
        <div className="sd-row-text">
          <span className="sd-row-label">Password</span>
          <p className="sd-row-help">Change the password you sign in with.</p>
        </div>
        <div className="sd-row-control">
          {open ? null : (
            <button className="sd-btn" type="button" onClick={() => setOpen(true)}>
              Change
            </button>
          )}
        </div>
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
    <div className="sd-feedback">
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
        <p className="sd-row-help">No answer has been marked not helpful yet.</p>
      )}
    </div>
  );
}
