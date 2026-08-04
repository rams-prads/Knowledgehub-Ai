import axios from "axios";

import type { ChatResponse, DocumentRecord } from "../types/api";

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || "/api",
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

export async function getHealth(): Promise<"healthy" | "offline"> {
  try {
    const response = await api.get<{ status: string }>("/health");
    return response.data.status === "healthy" ? "healthy" : "offline";
  } catch {
    return "offline";
  }
}
