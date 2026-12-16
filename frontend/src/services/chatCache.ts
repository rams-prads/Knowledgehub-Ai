import type { ConversationSummary } from "../types/api";

/**
 * The last chat list this browser saw, so the sidebar can show it at once
 * while the server wakes up, instead of an empty list that looks as if the
 * chats were lost. Kept per user, and cleared on sign-out.
 */
const prefix = "knowledgehub.chats.";

function keyFor(userId: string | null): string {
  return `${prefix}${userId ?? "local"}`;
}

function isSummary(value: unknown): value is ConversationSummary {
  const item = value as ConversationSummary | null;
  return typeof item?.id === "string" && typeof item?.title === "string" && typeof item?.updated_at === "string";
}

export function readCachedChats(userId: string | null): ConversationSummary[] | null {
  try {
    const stored = window.localStorage.getItem(keyFor(userId));
    if (!stored) return null;
    const parsed = JSON.parse(stored) as unknown;
    return Array.isArray(parsed) ? parsed.filter(isSummary) : null;
  } catch {
    return null;
  }
}

export function saveCachedChats(userId: string | null, conversations: ConversationSummary[]) {
  try {
    window.localStorage.setItem(keyFor(userId), JSON.stringify(conversations));
  } catch {
    // Storage full or blocked: the list just loads from the server next time.
  }
}

export function forgetCachedChats() {
  try {
    for (let index = window.localStorage.length - 1; index >= 0; index -= 1) {
      const key = window.localStorage.key(index);
      if (key?.startsWith(prefix)) window.localStorage.removeItem(key);
    }
  } catch {
    // Nothing to clear.
  }
}
