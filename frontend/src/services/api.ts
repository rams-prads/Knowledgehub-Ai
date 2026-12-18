import axios from "axios";
import type { AxiosError, InternalAxiosRequestConfig } from "axios";

import type {
  AdminOverview,
  BootstrapData,
  FeedbackSummary,
  SettingField,
  SettingValue,
  UserRole,
  ChatMode,
  ChatResponse,
  ChunkRecord,
  Confidence,
  ConversationDetail,
  ConversationSummary,
  DocumentRecord,
  OutlineEntry,
  QueryInfo,
  SavedIds,
  ServerInfo,
  SessionInfo,
  SourceRecord,
  UserRecord,
  Verification,
} from "../types/api";

export const baseURL = import.meta.env.VITE_API_BASE_URL || "/api";

const api = axios.create({
  baseURL,
  withCredentials: true,
});

/** Fired when the server says the session has ended (401), so the app can
 *  show the sign-in screen again instead of a page of errors. */
export const signedOutEvent = "knowledgehub:signed-out";

export function announceSignedOut() {
  window.dispatchEvent(new Event(signedOutEvent));
}

/** Reads give up after this long and are tried again. A server waking from
 *  sleep answers in under ten seconds, so this only cuts off a request that
 *  has truly stalled (for example one sent just before the laptop slept). */
const READ_TIMEOUT_MS = 25_000;

/** Waits before each new try of a failed read: about 1, 2 and 4 seconds. */
const RETRY_DELAYS_MS = [1_000, 2_000, 4_000];

type RetryConfig = InternalAxiosRequestConfig & { retryCount?: number };

api.interceptors.request.use((config) => {
  if ((config.method ?? "get").toLowerCase() === "get" && !config.timeout) {
    config.timeout = READ_TIMEOUT_MS;
  }
  return config;
});

/** A failure worth trying again: no answer at all (network dropped, request
 *  timed out) or the host or database saying it is not ready yet. */
export function isTemporaryFailure(error: unknown): boolean {
  if (!axios.isAxiosError(error)) return false;
  if (!error.response) return error.code !== "ERR_CANCELED";
  return [408, 429, 500, 502, 503, 504].includes(error.response.status);
}

function retryDelay(error: AxiosError, attempt: number): number {
  const asked = Number(error.response?.headers?.["retry-after"]);
  const base = RETRY_DELAYS_MS[attempt] ?? 4_000;
  return Number.isFinite(asked) && asked > 0 ? Math.min(asked * 1000, 5_000) : base;
}

api.interceptors.response.use(undefined, async (error) => {
  const config = (error as AxiosError)?.config as RetryConfig | undefined;
  const url = String(config?.url ?? "");

  if (axios.isAxiosError(error) && error.response?.status === 401 && !url.startsWith("/auth/") && url !== "/bootstrap") {
    announceSignedOut();
  }

  // Reads change nothing, so a read that failed for a passing reason is
  // simply sent again. Writes are never repeated here: a second upload or
  // delete could do the thing twice.
  const attempt = config?.retryCount ?? 0;
  if (
    config &&
    (config.method ?? "get").toLowerCase() === "get" &&
    attempt < RETRY_DELAYS_MS.length &&
    isTemporaryFailure(error) &&
    !config.signal?.aborted
  ) {
    config.retryCount = attempt + 1;
    await new Promise((resolve) => window.setTimeout(resolve, retryDelay(error as AxiosError, attempt)));
    return api.request(config);
  }

  return Promise.reject(error);
});

// ---------------------------------------------------------------------- login

/** Session, server info, chats and library in one request (see
 *  services/startup.ts for why). */
export async function getBootstrap(): Promise<BootstrapData> {
  const response = await api.get<BootstrapData>("/bootstrap");
  return response.data;
}

export async function getSession(): Promise<SessionInfo> {
  const response = await api.get<SessionInfo>("/auth/session");
  return response.data;
}

export async function signIn(username: string, password: string): Promise<UserRecord> {
  const response = await api.post<{ user: UserRecord }>("/auth/login", { username, password });
  return response.data.user;
}

export async function signOut(): Promise<void> {
  await api.post("/auth/logout");
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await api.post("/auth/password", { current_password: currentPassword, new_password: newPassword });
}

/** The server's own explanation for a failed request, when it sent one. */
export function errorMessage(error: unknown, fallback: string): string {
  if (axios.isAxiosError(error)) {
    const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail;
    if (typeof detail === "string") {
      return detail;
    }
  }

  return error instanceof Error ? error.message : fallback;
}

// ------------------------------------------------------------------ documents

/** Some hosts (Vercel) refuse request bodies over about 4.5 MB, so larger
 *  files go up in pieces and small ones in batches under this size. */
const UPLOAD_LIMIT = 3.5 * 1024 * 1024;

async function uploadBatch(files: File[]): Promise<DocumentRecord[]> {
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

function newUploadId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function uploadInParts(file: File): Promise<DocumentRecord[]> {
  const uploadId = newUploadId();
  const parts = Math.ceil(file.size / UPLOAD_LIMIT);

  for (let index = 0; index < parts; index += 1) {
    const piece = file.slice(index * UPLOAD_LIMIT, (index + 1) * UPLOAD_LIMIT);
    await api.put(`/documents/uploads/${uploadId}/parts/${index}`, piece, {
      headers: { "Content-Type": "application/octet-stream" },
    });
  }

  const response = await api.post<DocumentRecord[]>(`/documents/uploads/${uploadId}/complete`, {
    filename: file.name,
    parts,
  });

  return response.data;
}

export async function uploadDocuments(files: File[]): Promise<DocumentRecord[]> {
  const results: DocumentRecord[] = [];
  let batch: File[] = [];
  let batchSize = 0;

  const sendBatch = async () => {
    if (batch.length > 0) {
      results.push(...(await uploadBatch(batch)));
      batch = [];
      batchSize = 0;
    }
  };

  for (const file of files) {
    if (file.size > UPLOAD_LIMIT) {
      await sendBatch();
      results.push(...(await uploadInParts(file)));
      continue;
    }

    if (batchSize + file.size > UPLOAD_LIMIT) {
      await sendBatch();
    }

    batch.push(file);
    batchSize += file.size;
  }

  await sendBatch();
  return results;
}

export async function getDocuments(): Promise<DocumentRecord[]> {
  const response = await api.get<DocumentRecord[]>("/documents");
  return response.data;
}

export async function renameDocument(id: string, name: string): Promise<DocumentRecord> {
  const response = await api.patch<DocumentRecord>(`/documents/${id}`, {
    original_filename: name,
  });
  return response.data;
}

export async function reindexDocument(id: string): Promise<DocumentRecord> {
  const response = await api.post<DocumentRecord>(`/documents/${id}/reindex`);
  return response.data;
}

export async function continueIndexing(id: string): Promise<DocumentRecord> {
  const response = await api.post<DocumentRecord>(`/documents/${id}/continue`);
  return response.data;
}

export async function deleteDocument(id: string): Promise<void> {
  await api.delete(`/documents/${id}`);
}

export async function getOutline(id: string): Promise<OutlineEntry[]> {
  const response = await api.get<OutlineEntry[]>(`/documents/${id}/outline`);
  return response.data;
}

export async function getChunks(id: string, start: number, limit: number): Promise<ChunkRecord[]> {
  const response = await api.get<ChunkRecord[]>(`/documents/${id}/chunks`, {
    params: { start: Math.max(start, 0), limit },
  });
  return response.data;
}

/** The original file, opened at a physical page when it is a PDF. */
export function documentFileUrl(id: string, page?: number | null): string {
  const url = `${baseURL}/documents/${id}/file`;
  return page ? `${url}#page=${page}` : url;
}

// ----------------------------------------------------------------------- chat

export interface ChatOptions {
  documentId?: string;
  documentIds?: string[];
  mode?: ChatMode;
  conversationId?: string | null;
}

function chatBody(query: string, options: ChatOptions) {
  return {
    query,
    document_id: options.documentId ?? null,
    document_ids: options.documentIds ?? null,
    mode: options.mode ?? "answer",
    conversation_id: options.conversationId ?? null,
  };
}

export async function sendChatMessage(
  query: string,
  options: ChatOptions = {},
): Promise<ChatResponse> {
  const response = await api.post<ChatResponse>("/chat", chatBody(query, options));
  return response.data;
}

export interface StreamStatus {
  stage: "understanding" | "searching" | "writing" | string;
  message: string;
}

export interface ChatStreamHandlers {
  onStatus?: (status: StreamStatus) => void;
  onQuery?: (query: QueryInfo) => void;
  onSources: (sources: SourceRecord[], confidence?: Confidence) => void;
  onDelta: (text: string) => void;
  /** The text streamed so far is void: the model dropped the answer partway
   * and it is being written again from the start. */
  onReset?: (message: string) => void;
  onVerification?: (verification: Verification) => void;
  onDone?: (saved: SavedIds) => void;
}

/**
 * Streams a chat answer over SSE (`POST /chat/stream`).
 *
 * Resolves when the stream ends; rejects on HTTP failure or a server-sent
 * `error` event. axios cannot stream in the browser, so this uses
 * fetch + ReadableStream.
 */
export async function streamChatMessage(
  query: string,
  options: ChatOptions,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${baseURL}/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify(chatBody(query, options)),
    signal,
  });

  if (response.status === 401) {
    announceSignedOut();
  }

  if (!response.ok || !response.body) {
    let detail = "";
    try {
      detail = ((await response.json()) as { detail?: string }).detail ?? "";
    } catch {
      // Not JSON.
    }
    throw new Error(detail || `The chat request failed (${response.status}).`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let streamError: string | null = null;
  let finished = false;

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

    let payload: Record<string, unknown>;
    try {
      payload = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
    } catch {
      return;
    }

    switch (event) {
      case "status":
        handlers.onStatus?.(payload as unknown as StreamStatus);
        break;
      case "query":
        handlers.onQuery?.(payload as unknown as QueryInfo);
        break;
      case "sources":
        handlers.onSources(
          (payload.sources as SourceRecord[] | undefined) ?? [],
          payload.confidence as Confidence | undefined,
        );
        break;
      case "delta":
        handlers.onDelta((payload.text as string | undefined) ?? "");
        break;
      case "reset":
        handlers.onReset?.((payload.message as string | undefined) ?? "Writing the answer again");
        break;
      case "verification":
        handlers.onVerification?.(payload as unknown as Verification);
        break;
      case "done":
        finished = true;
        handlers.onDone?.(payload as SavedIds);
        break;
      case "error":
        streamError = (payload.message as string | undefined) ?? "The answer stream failed.";
        break;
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

  if (buffer.trim()) {
    processFrame(buffer);
  }

  if (streamError) {
    throw new Error(streamError);
  }

  if (!finished && !signal?.aborted) {
    // The server stopped sending before the answer finished, for example
    // when the host cut the request off at its time limit.
    throw new Error("The answer was cut off before it finished. Ask again in a moment.");
  }
}

// -------------------------------------------------------------- conversations

export async function getConversations(search?: string): Promise<ConversationSummary[]> {
  const response = await api.get<ConversationSummary[]>("/conversations", {
    params: search ? { q: search } : undefined,
  });
  return response.data;
}

export async function getConversation(id: string): Promise<ConversationDetail> {
  const response = await api.get<ConversationDetail>(`/conversations/${id}`);
  return response.data;
}

export async function renameConversation(id: string, title: string): Promise<ConversationSummary> {
  const response = await api.patch<ConversationSummary>(`/conversations/${id}`, { title });
  return response.data;
}

export async function deleteConversation(id: string): Promise<void> {
  await api.delete(`/conversations/${id}`);
}

export function conversationExportUrl(id: string, format: "md" | "docx"): string {
  return `${baseURL}/conversations/${id}/export?format=${format}`;
}

export async function sendFeedback(
  messageId: string,
  rating: -1 | 0 | 1,
  comment?: string,
): Promise<void> {
  await api.post(`/messages/${messageId}/feedback`, { rating, comment: comment ?? null });
}

// --------------------------------------------------------------------- server

export async function getHealth(): Promise<"healthy" | "offline"> {
  try {
    const response = await api.get<{ status: string }>("/health");
    return response.data.status === "healthy" ? "healthy" : "offline";
  } catch {
    return "offline";
  }
}

export async function getInfo(): Promise<ServerInfo | null> {
  try {
    const response = await api.get<ServerInfo>("/info");
    return response.data;
  } catch {
    return null;
  }
}

// ------------------------------------------------------------------ admin

export async function getSettings(): Promise<SettingField[]> {
  const response = await api.get<{ fields: SettingField[] }>("/admin/settings");
  return response.data.fields;
}

export async function saveSettings(values: Record<string, SettingValue>): Promise<SettingField[]> {
  const response = await api.put<{ fields: SettingField[] }>("/admin/settings", { values });
  return response.data.fields;
}

export async function resetSettings(keys?: string[]): Promise<SettingField[]> {
  const response = await api.post<{ fields: SettingField[] }>("/admin/settings/reset", { keys: keys ?? null });
  return response.data.fields;
}

export async function getAdminOverview(): Promise<AdminOverview> {
  const response = await api.get<AdminOverview>("/admin/overview");
  return response.data;
}

export async function getFeedbackSummary(): Promise<FeedbackSummary> {
  const response = await api.get<FeedbackSummary>("/feedback");
  return response.data;
}

export async function getUsers(): Promise<UserRecord[]> {
  const response = await api.get<UserRecord[]>("/users");
  return response.data;
}

export async function createUser(user: {
  username: string;
  password: string;
  role: UserRole;
  display_name: string | null;
}): Promise<UserRecord> {
  const response = await api.post<UserRecord>("/users", user);
  return response.data;
}

export async function deleteUser(id: string): Promise<void> {
  await api.delete(`/users/${id}`);
}
