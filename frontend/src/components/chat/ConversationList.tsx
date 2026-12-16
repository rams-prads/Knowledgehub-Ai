import { Check, Pencil, RotateCw, Scale, Search, Trash2, X } from "lucide-react";
import { useId, useState } from "react";

import type { HistoryStatus } from "../../hooks/useConversations";
import type { ConversationSummary } from "../../types/api";

interface ConversationListProps {
  conversations: ConversationSummary[];
  activeId: string | null;
  search: string;
  /** Whether the list is the server's yet; defaults to ready. */
  status?: HistoryStatus;
  /** Ask the server for the list again after a failure. */
  onRetry?: () => void;
  onSearch: (value: string) => void;
  onSelect: (id: string) => void;
  /** Kept for callers that pass it; the sidebar has its own New chat. */
  onNew?: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
}

function parse(iso: string): Date {
  return new Date(iso.endsWith("Z") || /[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
}

/** Today / Yesterday / Previous 7 days / Older, like most chat apps. */
function groupOf(iso: string, now: Date): string {
  const date = parse(iso);
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const day = 24 * 60 * 60 * 1000;
  const time = date.getTime();

  if (time >= startOfToday) return "Today";
  if (time >= startOfToday - day) return "Yesterday";
  if (time >= startOfToday - 7 * day) return "Previous 7 days";
  return "Older";
}

export default function ConversationList({
  conversations,
  activeId,
  search,
  status = "ready",
  onRetry,
  onSearch,
  onSelect,
  onRename,
  onDelete,
}: ConversationListProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const [searching, setSearching] = useState(search.length > 0);
  const headingId = useId();

  const now = new Date();
  const groups: Array<{ name: string; items: ConversationSummary[] }> = [];
  for (const conversation of conversations) {
    const name = groupOf(conversation.updated_at, now);
    const last = groups[groups.length - 1];
    if (last && last.name === name) last.items.push(conversation);
    else groups.push({ name, items: [conversation] });
  }

  return (
    <section aria-labelledby={headingId} className="history">
      <div className="history-head">
        <h2 id={headingId}>Recents</h2>
        <button
          aria-label={searching ? "Close search" : "Search chats"}
          aria-pressed={searching}
          className="icon-btn small"
          title={searching ? "Close search" : "Search chats"}
          type="button"
          onClick={() => {
            if (searching) onSearch("");
            setSearching((value) => !value);
          }}
        >
          {searching ? <X size={14} /> : <Search size={14} />}
        </button>
      </div>

      {searching ? (
        <label className="history-search">
          <Search aria-hidden="true" size={14} />
          <span className="sr-only">Search conversations</span>
          <input
            autoFocus
            placeholder="Search chats"
            type="search"
            value={search}
            onChange={(event) => onSearch(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                onSearch("");
                setSearching(false);
              }
            }}
          />
        </label>
      ) : null}

      <div className="history-scroll">
        {status === "error" ? (
          <div className="history-problem" role="alert">
            <span>
              {conversations.length === 0 ? "Couldn’t load your chats." : "Couldn’t refresh your chats."}
            </span>
            {onRetry ? (
              <button className="history-retry" type="button" onClick={onRetry}>
                <RotateCw aria-hidden="true" size={13} />
                Try again
              </button>
            ) : null}
          </div>
        ) : null}

        {conversations.length === 0 && status === "loading" ? (
          <div aria-busy="true" aria-label="Loading your chats" className="history-loading" role="status">
            <span />
            <span />
            <span />
          </div>
        ) : null}

        {conversations.length === 0 && status === "ready" ? (
          <p className="history-empty">
            {search ? "No chat matches that search." : "Your chats will appear here."}
          </p>
        ) : null}

        {groups.map((group) => (
          <div className="history-group" key={group.name}>
            <h3>{group.name}</h3>
            <ul className="history-list">
              {group.items.map((conversation) => (
                <li
                  className={`history-item ${conversation.id === activeId ? "is-active" : ""} ${
                    confirmingId === conversation.id ? "is-confirming" : ""
                  }`}
                  key={conversation.id}
                >
                  {editingId === conversation.id ? (
                    <form
                      className="history-edit"
                      onSubmit={(event) => {
                        event.preventDefault();
                        if (draft.trim()) onRename(conversation.id, draft.trim());
                        setEditingId(null);
                      }}
                    >
                      <input
                        aria-label="Conversation name"
                        autoFocus
                        maxLength={200}
                        value={draft}
                        onChange={(event) => setDraft(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Escape") setEditingId(null);
                        }}
                      />
                      <button aria-label="Save name" className="icon-btn small" type="submit">
                        <Check size={14} />
                      </button>
                    </form>
                  ) : confirmingId === conversation.id ? (
                    <div className="history-confirm">
                      <span>Delete this chat?</span>
                      <button
                        className="danger"
                        type="button"
                        onClick={() => {
                          onDelete(conversation.id);
                          setConfirmingId(null);
                        }}
                      >
                        Delete
                      </button>
                      <button
                        aria-label="Keep"
                        className="icon-btn small"
                        type="button"
                        onClick={() => setConfirmingId(null)}
                      >
                        <X size={14} />
                      </button>
                    </div>
                  ) : (
                    <>
                      <button
                        aria-current={conversation.id === activeId ? "true" : undefined}
                        className="history-open"
                        title={conversation.title}
                        type="button"
                        onClick={() => onSelect(conversation.id)}
                      >
                        {conversation.mode === "dispute" ? (
                          <Scale aria-label="Dispute analysis" className="history-mode" size={13} />
                        ) : null}
                        <span className="history-title">{conversation.title}</span>
                      </button>
                      <span className="history-tools">
                        <button
                          aria-label="Rename"
                          className="icon-btn small"
                          title="Rename"
                          type="button"
                          onClick={() => {
                            setDraft(conversation.title);
                            setEditingId(conversation.id);
                          }}
                        >
                          <Pencil size={13} />
                        </button>
                        <button
                          aria-label="Delete"
                          className="icon-btn small"
                          title="Delete"
                          type="button"
                          onClick={() => setConfirmingId(conversation.id)}
                        >
                          <Trash2 size={13} />
                        </button>
                      </span>
                    </>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}
