import { useCallback, useEffect, useState } from "react";

import { deleteConversation, getConversations, renameConversation } from "../services/api";
import type { ConversationSummary } from "../types/api";

const SEARCH_DELAY_MS = 250;

/** Saved conversations, newest first, with an optional text search. */
export function useConversations() {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [search, setSearch] = useState("");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;

    const timer = window.setTimeout(() => {
      getConversations(search.trim() || undefined)
        .then((loaded) => {
          if (!cancelled) setConversations(loaded);
        })
        .catch(() => {
          // Server unreachable: keep the list as it is.
        });
    }, search ? SEARCH_DELAY_MS : 0);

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

  return { conversations, search, setSearch, refresh, rename, remove };
}
