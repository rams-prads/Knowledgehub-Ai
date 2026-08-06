import { useCallback, useEffect, useState } from "react";

import { getDocuments } from "../services/api";
import type { DocumentRecord } from "../types/api";

const documentsStorageKey = "knowledgehub.documents";
const pollIntervalMs = 2500;

function loadStoredDocuments(): DocumentRecord[] {
  const storedDocuments = window.localStorage.getItem(documentsStorageKey);
  if (!storedDocuments) {
    return [];
  }

  try {
    const parsed: unknown = JSON.parse(storedDocuments);
    if (!Array.isArray(parsed)) {
      return [];
    }

    return (parsed as DocumentRecord[]).filter(
      (document) =>
        typeof document?.id === "string" &&
        document.id.length > 0 &&
        typeof document?.original_filename === "string",
    );
  } catch {
    return [];
  }
}

/**
 * The list of documents uploaded from this browser ("session" scope).
 *
 * Membership is defined locally (localStorage), but field values —
 * in particular the ingestion status — are refreshed from the server,
 * which polls while any document is still processing.
 */
export function useDocuments() {
  const [documents, setDocuments] = useState<DocumentRecord[]>(loadStoredDocuments);

  useEffect(() => {
    window.localStorage.setItem(documentsStorageKey, JSON.stringify(documents));
  }, [documents]);

  const refresh = useCallback(async () => {
    try {
      const serverDocuments = await getDocuments();
      const byId = new Map(serverDocuments.map((document) => [document.id, document]));

      setDocuments((current) =>
        current
          .filter((document) => byId.has(document.id))
          .map((document) => byId.get(document.id) as DocumentRecord),
      );
    } catch {
      // Backend unreachable — keep the local fallback copy.
    }
  }, []);

  useEffect(() => {
    void refresh();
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

  const addDocument = useCallback((document: DocumentRecord) => {
    setDocuments((current) => [
      document,
      ...current.filter((item) => item.id !== document.id),
    ]);
  }, []);

  return { documents, refresh, addDocument };
}
