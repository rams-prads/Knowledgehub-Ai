import { Check, MessageSquare, Pencil, Plus, Scale, Search, Trash2, X } from "lucide-react";
import { useState } from "react";

import type { ConversationSummary } from "../../types/api";

interface ConversationListProps {
  conversations: ConversationSummary[];
  activeId: string | null;
  search: string;
  onSearch: (value: string) => void;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
}

function when(iso: string): string {
  const date = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  const today = new Date();

  if (date.toDateString() === today.toDateString()) {
    return date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  return date.toLocaleDateString([], { day: "numeric", month: "short" });
}

export default function ConversationList({
  conversations,
  activeId,
  search,
  onSearch,
  onSelect,
  onNew,
  onRename,
  onDelete,
}: ConversationListProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [confirmingId, setConfirmingId] = useState<string | null>(null);

  return (
    <div className="history">
      <div className="history-header">
        <span className="kh-note-title">Chat history</span>
        <button className="history-new" title="New chat" type="button" onClick={onNew}>
          <Plus size={15} />
        </button>
      </div>

      <label className="history-search">
        <Search size={14} />
        <input
          placeholder="Search conversations"
          type="search"
          value={search}
          onChange={(event) => onSearch(event.target.value)}
        />
      </label>

      <ul className="history-list">
        {conversations.length === 0 ? (
          <li className="history-empty">{search ? "No matches." : "Your questions will appear here."}</li>
        ) : null}

        {conversations.map((conversation) => (
          <li className={`history-item ${conversation.id === activeId ? "is-active" : ""}`} key={conversation.id}>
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
                  autoFocus
                  maxLength={200}
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Escape") setEditingId(null);
                  }}
                />
                <button aria-label="Save name" type="submit">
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
                <button aria-label="Keep" type="button" onClick={() => setConfirmingId(null)}>
                  <X size={14} />
                </button>
              </div>
            ) : (
              <>
                <button className="history-open" type="button" onClick={() => onSelect(conversation.id)}>
                  {conversation.mode === "dispute" ? <Scale size={14} /> : <MessageSquare size={14} />}
                  <span className="history-title">{conversation.title}</span>
                  <span className="history-time">{when(conversation.updated_at)}</span>
                </button>
                <span className="history-tools">
                  <button
                    aria-label="Rename"
                    title="Rename"
                    type="button"
                    onClick={() => {
                      setDraft(conversation.title);
                      setEditingId(conversation.id);
                    }}
                  >
                    <Pencil size={13} />
                  </button>
                  <button aria-label="Delete" title="Delete" type="button" onClick={() => setConfirmingId(conversation.id)}>
                    <Trash2 size={13} />
                  </button>
                </span>
              </>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
