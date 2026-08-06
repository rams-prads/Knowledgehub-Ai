import axios from "axios";

import type { ChatResponse, DocumentRecord, SourceRecord } from "../types/api";

const baseURL = import.meta.env.VITE_API_BASE_URL || "/api";

const api = axios.create({
  baseURL,
});

export async function uploadDocuments(files: File[]): Promise<DocumentRecord[]> {
  const formData = new FormData();
  for (const file of files) {
    formData.append("files", file);
  }

  const response = await api.post<DocumentRecord[]>("/documents/upload", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
  });

  return response.data;
}

export async function getDocuments(): Promise<DocumentRecord[]> {
  const response = await api.get<DocumentRecord[]>("/documents");
  return response.data;
}

export interface ChatScopeOptions {
  documentId?: string;
  documentIds?: string[];
}

export async function sendChatMessage(
  query: string,
  scope: ChatScopeOptions = {},
): Promise<ChatResponse> {
  const response = await api.post<ChatResponse>("/chat", {
    query,
    top_k: 5,
    document_id: scope.documentId ?? null,
    document_ids: scope.documentIds ?? null,
  });

  return response.data;
}

export interface ChatStreamHandlers {
  onSources: (sources: SourceRecord[]) => void;
  onDelta: (text: string) => void;
}

interface StreamFramePayload {
  sources?: SourceRecord[];
  text?: string;
  message?: string;
}

/**
 * Streams a chat answer over SSE (`POST /chat/stream`).
 *
 * Resolves when the server sends the `done` event (or the stream ends);
 * rejects on HTTP failure or a server-sent `error` event. axios cannot
 * stream in the browser, so this uses fetch + ReadableStream.
 */
export async function streamChatMessage(
  query: string,
  scope: ChatScopeOptions,
  handlers: ChatStreamHandlers,
): Promise<void> {
  const response = await fetch(`${baseURL}/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      query,
      top_k: 5,
      document_id: scope.documentId ?? null,
      document_ids: scope.documentIds ?? null,
    }),
  });

  if (!response.ok || !response.body) {
    throw new Error(`The chat stream request failed (${response.status}).`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let streamError: string | null = null;

  const processFrame = (frame: string) => {
    let event = "message";
    const dataLines: string[] = [];

    for (const line of frame.split("\n")) {
      if (line.startsWith("event:")) {
        event = line.slice("event:".length).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice("data:".length).trim());
      }
    }

    if (dataLines.length === 0) {
      return;
    }

    let payload: StreamFramePayload;
    try {
      payload = JSON.parse(dataLines.join("\n")) as StreamFramePayload;
    } catch {
      return;
    }

    if (event === "sources") {
      handlers.onSources(payload.sources ?? []);
    } else if (event === "delta") {
      handlers.onDelta(payload.text ?? "");
    } else if (event === "error") {
      streamError = payload.message ?? "The answer stream failed.";
    }
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }

    buffer += decoder.decode(value, { stream: true });

    let separatorIndex = buffer.indexOf("\n\n");
    while (separatorIndex !== -1) {
      processFrame(buffer.slice(0, separatorIndex));
      buffer = buffer.slice(separatorIndex + 2);
      separatorIndex = buffer.indexOf("\n\n");
    }
  }

  if (streamError) {
    throw new Error(streamError);
  }
}

export async function getHealth(): Promise<"healthy" | "offline"> {
  try {
    const response = await api.get<{ status: string }>("/health");
    return response.data.status === "healthy" ? "healthy" : "offline";
  } catch {
    return "offline";
  }
}
