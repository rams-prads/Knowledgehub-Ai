/**
 * Which chat this browser tab is on.
 *
 * Kept in sessionStorage, which belongs to one tab: a reload stays on the
 * same chat, but a new tab starts with an empty slot and so opens a new chat.
 * Older versions kept it in localStorage, shared by every tab, which made each
 * new tab reopen the last chat; that copy is cleared the first time this runs.
 */
const storageKey = "knowledgehub.conversationId";

export function readCurrentChat(): string | null {
  try {
    window.localStorage.removeItem(storageKey);
  } catch {
    // Storage can be blocked (private mode, strict settings); nothing to clear then.
  }
  try {
    return window.sessionStorage.getItem(storageKey);
  } catch {
    return null;
  }
}

export function saveCurrentChat(conversationId: string | null) {
  try {
    if (conversationId) {
      window.sessionStorage.setItem(storageKey, conversationId);
    } else {
      window.sessionStorage.removeItem(storageKey);
    }
  } catch {
    // Without storage the tab simply opens a new chat after a reload.
  }
}
