import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { continueIndexing, getDocuments } from "../services/api";
import type { DocumentRecord } from "../types/api";

const documentsCacheKey = "knowledgehub.documents";
const sessionIdsStorageKey = "knowledgehub.sessionDocumentIds";
const pollIntervalMs = 2500;

function readJson(key: string): unknown {
  const stored = window.localStorage.getItem(key);
  if (!stored) {
    return null;
  }

  try {
    return JSON.parse(stored) as unknown;
  } catch {
    return null;
  }
}

function isDocumentRecord(value: unknown): value is DocumentRecord {
  const document = value as DocumentRecord | null;
  return (
    typeof document?.id === "string" &&
    document.id.length > 0 &&
    typeof document?.original_filename === "string"
  );
}

function loadCachedDocuments(): DocumentRecord[] {
  const parsed = readJson(documentsCacheKey);
  return Array.isArray(parsed) ? parsed.filter(isDocumentRecord) : [];
}

function loadSessionIds(): string[] {
  const parsed = readJson(sessionIdsStorageKey);
  if (Array.isArray(parsed)) {
    return parsed.filter((id): id is string => typeof id === "string");
  }

  // Before this key existed, documentsCacheKey held exactly the uploads made
  // from this browser, so it is the right seed for the session scope.
  return loadCachedDocuments().map((document) => document.id);
}

/**
 * Every document indexed in PostgreSQL, plus which of them were uploaded from
 * this browser.
 *
 * The server is the source of truth for the list: what it returns is what the
 * assistant can actually retrieve, so showing anything else invites the
 * "my document is missing but answers still cite it" confusion. localStorage
 * holds only two things — a cache for the first paint, and the set of ids
 * uploaded here, which is what the "Uploaded files only" scope means.
 */
export function useDocuments() {
  const [documents, setDocuments] = useState<DocumentRecord[]>(loadCachedDocuments);
  const [sessionDocumentIds, setSessionDocumentIds] = useState<string[]>(loadSessionIds);

  useEffect(() => {
    window.localStorage.setItem(documentsCacheKey, JSON.stringify(documents));
  }, [documents]);

  useEffect(() => {
    window.localStorage.setItem(sessionIdsStorageKey, JSON.stringify(sessionDocumentIds));
  }, [sessionDocumentIds]);

  const refresh = useCallback(async () => {
    try {
      setDocuments(await getDocuments());
    } catch {
      // Backend unreachable — keep the cached copy.
    }
  }, []);

  // Initial load. The state update happens in the promise callback, not
  // synchronously in the effect body, which keeps react-hooks happy and
  // avoids a cascading render on mount.
  useEffect(() => {
    let cancelled = false;

    getDocuments()
      .then((loaded) => {
        if (!cancelled) {
          setDocuments(loaded);
        }
      })
      .catch(() => {
        // Backend unreachable — keep the cached copy.
      });

    return () => {
      cancelled = true;
    };
  }, []);

  // A tab left open goes stale the moment anything is uploaded from another
  // tab, browser, or machine. Re-read whenever this one comes back to the fore.
  useEffect(() => {
    function handleVisibilityChange() {
      if (window.document.visibilityState === "visible") {
        void refresh();
      }
    }

    window.document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("focus", handleVisibilityChange);

    return () => {
      window.document.removeEventListener("visibilitychange", handleVisibilityChange);
      window.removeEventListener("focus", handleVisibilityChange);
    };
  }, [refresh]);

  const hasProcessing = documents.some(
    (document) => document.status === "processing",
  );

  useEffect(() => {
    if (!hasProcessing) {
      return;
    }

    const interval = window.setInterval(() => {
      void refresh();
    }, pollIntervalMs);

    return () => window.clearInterval(interval);
  }, [hasProcessing, refresh]);

  // A long book takes more than one request to index (the host stops each
  // request after a few minutes). While one is unfinished and its sections
  // exist, ask the server to carry on, one request at a time. Readers who
  // are not admins get a 403 and simply wait for an admin's tab.
  const continuing = useRef<string | null>(null);
  const continueAllowed = useRef(true);
  const stalled = documents.find(
    (document) =>
      document.status === "processing" &&
      ((document.chunk_count ?? 0) > 0 || (document.scanned_pages ?? 0) > 0),
  );
  const stalledId = stalled?.id ?? null;

  useEffect(() => {
    if (!stalledId || continuing.current || !continueAllowed.current) {
      return;
    }

    continuing.current = stalledId;

    continueIndexing(stalledId)
      .then((updated) => {
        setDocuments((current) => current.map((item) => (item.id === updated.id ? { ...item, ...updated } : item)));
        // Another request is still on it (reading scanned pages takes a
        // while); look again in a few seconds instead of asking at once.
        window.setTimeout(
          () => {
            continuing.current = null;
            void refresh();
          },
          updated.busy ? 8000 : 0,
        );
      })
      .catch((error: { response?: { status?: number } }) => {
        const status = error?.response?.status;
        if (status === 401 || status === 403) {
          continueAllowed.current = false;
        }
        // A request stopped by the host still saved its progress; wait a
        // moment before the next one so a real fault does not loop fast.
        window.setTimeout(() => {
          continuing.current = null;
          void refresh();
        }, 5000);
      });
  }, [stalledId, documents, refresh]);

  const addDocument = useCallback((document: DocumentRecord) => {
    setDocuments((current) => [
      document,
      ...current.filter((item) => item.id !== document.id),
    ]);
    setSessionDocumentIds((current) =>
      current.includes(document.id) ? current : [document.id, ...current],
    );
  }, []);

  const replaceDocument = useCallback((document: DocumentRecord) => {
    setDocuments((current) => current.map((item) => (item.id === document.id ? { ...item, ...document } : item)));
  }, []);

  const removeDocument = useCallback((id: string) => {
    setDocuments((current) => current.filter((item) => item.id !== id));
    setSessionDocumentIds((current) => current.filter((item) => item !== id));
  }, []);

  // Intersected with the server list so a document deleted from the database
  // can never linger in the session scope.
  const sessionDocuments = useMemo(
    () => documents.filter((document) => sessionDocumentIds.includes(document.id)),
    [documents, sessionDocumentIds],
  );

  return { documents, sessionDocuments, refresh, addDocument, replaceDocument, removeDocument };
}
