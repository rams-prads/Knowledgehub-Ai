import { useCallback, useEffect, useRef, useState } from "react";

import { useSession } from "../components/auth/session";
import { deleteConversation, getConversations, renameConversation } from "../services/api";
import { readCachedChats, saveCachedChats } from "../services/chatCache";
import { readStartup, useStartup } from "../services/startup";
import type { BootstrapData, ConversationSummary } from "../types/api";

const SEARCH_DELAY_MS = 250;

/** loading: no answer from the server yet (the list may be the cached one).
 *  ready: the list is the server's. error: the last request failed. */
export type HistoryStatus = "loading" | "ready" | "error";

/** The chats in an opening answer, if that answer was for this person. */
function chatsFor(data: BootstrapData | null, userId: string | null): ConversationSummary[] | null {
  if (!data?.conversations) return null;
  return (data.session.user?.id ?? null) === userId ? data.conversations : null;
}

function initialList(userId: string | null): { list: ConversationSummary[]; fresh: boolean } {
  const fromStartup = chatsFor(readStartup().data, userId);
  if (fromStartup) return { list: fromStartup, fresh: true };
  return { list: readCachedChats(userId) ?? [], fresh: false };
}

/**
 * Saved conversations, newest first, with an optional text search.
 *
 * The list comes with the app's opening request (services/startup.ts) and
 * is updated whenever that is asked again, for example on coming back to
 * the tab after a while. Until the server answers, the last list this
 * browser saw is shown, so a slow wake-up never looks like lost chats.
 */
export function useConversations() {
  const { user } = useSession();
  const userId = user?.id ?? null;
  const startup = useStartup();
  const [initial] = useState(() => initialList(userId));
  const [conversations, setConversations] = useState<ConversationSummary[]>(initial.list);
  const [status, setStatus] = useState<HistoryStatus>(initial.fresh ? "ready" : "loading");
  const [search, setSearch] = useState("");
  const [version, setVersion] = useState(0);
  const searchRef = useRef(search);
  // The opening request already brought the list: skip the first fetch.
  const skipFetch = useRef(initial.fresh);

  useEffect(() => {
    searchRef.current = search;
  }, [search]);

  // A fresh opening request (sign-in, coming back to the tab) brings the
  // whole list; use it unless a search is showing.
  useEffect(() => {
    const list = chatsFor(startup.data, userId);
    if (!list || searchRef.current.trim()) return;
    setConversations(list);
    setStatus("ready");
  }, [startup.data, userId]);

  // Remember the full list for the next visit.
  useEffect(() => {
    if (status === "ready" && !search.trim()) saveCachedChats(userId, conversations);
  }, [conversations, status, search, userId]);

  useEffect(() => {
    if (skipFetch.current) {
      skipFetch.current = false;
      return;
    }

    let cancelled = false;
    const query = search.trim();

    const timer = window.setTimeout(() => {
      setStatus((current) => (current === "error" ? "loading" : current));
      getConversations(query || undefined)
        .then((loaded) => {
          if (cancelled) return;
          setConversations(loaded);
          setStatus("ready");
        })
        .catch(() => {
          // Keep whatever list is showing; the sidebar offers a retry.
          if (!cancelled) setStatus("error");
        });
    }, query ? SEARCH_DELAY_MS : 0);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [search, version]);

  const refresh = useCallback(() => setVersion((value) => value + 1), []);

  const rename = useCallback(async (id: string, title: string) => {
    const updated = await renameConversation(id, title);
    setConversations((current) => current.map((item) => (item.id === id ? { ...item, title: updated.title } : item)));
  }, []);

  const remove = useCallback(async (id: string) => {
    await deleteConversation(id);
    setConversations((current) => current.filter((item) => item.id !== id));
  }, []);

  return { conversations, status, search, setSearch, refresh, rename, remove };
}
