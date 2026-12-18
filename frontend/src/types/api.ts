export type RetrievalScope = "session" | "database";

export type ChatMode = "answer" | "dispute";

export interface DocumentRecord {
  id: string;
  original_filename: string;
  status: string;
  error_message?: string | null;
  uploaded_at?: string;
  file_type?: string | null;
  file_size?: number | null;
  page_count?: number | null;
  chunk_count?: number | null;
  indexed_count?: number | null;
  warnings?: string | null;
  duplicate?: boolean;
  scanned_pages?: number | null;
  pages_read?: number | null;
  busy?: boolean;
}

export interface OutlineEntry {
  section_title: string;
  page_start?: number | null;
  page_index?: number | null;
  chunk_index: number;
}

export interface ChunkRecord {
  chunk_index: number;
  text: string;
  section_title?: string | null;
  page_start?: number | null;
  page_end?: number | null;
  page_index?: number | null;
}

export interface SourceRecord {
  document_id: string;
  filename: string;
  chunk_index: number;
  similarity: number | null;
  score?: number | null;
  section_title?: string | null;
  page_start?: number | null;
  page_end?: number | null;
  page_index?: number | null;
  is_neighbor?: boolean;
  text?: string;
}

export interface QuoteCheck {
  text: string;
  status: "verified" | "partial" | "unverified";
  coverage: number;
  document_id?: string | null;
  chunk_index?: number | null;
  section_title?: string | null;
  page_start?: number | null;
  page_end?: number | null;
}

export interface Verification {
  status: "verified" | "warning" | "none";
  quotes_total: number;
  quotes_verified: number;
  quotes: QuoteCheck[];
  cited_pages: number[];
  ungrounded_pages: number[];
}

export interface QueryInfo {
  standalone: string;
  variants: string[];
  keywords: string[];
  rewritten_by: string;
}

export interface Confidence {
  found: boolean;
  top_score: number | null;
  reranked: boolean;
}

export interface SavedIds {
  conversation_id?: string;
  conversation_title?: string;
  user_message_id?: string;
  message_id?: string;
}

export interface ChatResponse extends SavedIds {
  answer: string;
  sources: SourceRecord[];
  verification?: Verification | null;
  query?: QueryInfo;
  confidence?: Confidence;
}

export interface ChatMessageRecord {
  id: string;
  role: "user" | "assistant";
  content: string;
  mode?: ChatMode | null;
  sources?: SourceRecord[] | null;
  verification?: Verification | null;
  query?: QueryInfo | null;
  confidence?: Confidence | null;
  rating?: number | null;
  feedback?: string | null;
  // Saved message id, once the server has stored the answer.
  serverId?: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  mode: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ConversationDetail extends ConversationSummary {
  messages: Array<Omit<ChatMessageRecord, "serverId"> & { created_at: string }>;
}

export interface ServerInfo {
  app_name: string;
  llm_configured: boolean;
  answer_model: string;
  fallback_models: string[];
  embedding_model: string;
  reranker: string | null;
  query_rewrite: boolean;
  auth_enabled: boolean;
  max_upload_mb: number;
  ocr_enabled?: boolean;
}

// ---------------------------------------------------------------- login

export type UserRole = "admin" | "viewer";

export interface UserRecord {
  id: string;
  username: string;
  display_name: string | null;
  role: UserRole;
  created_at: string;
  last_login_at: string | null;
}

export interface SessionInfo {
  auth_enabled: boolean;
  user: UserRecord | null;
}

/** Everything the app needs to open, from GET /bootstrap. The lists are
 *  null when nobody is signed in. */
export interface BootstrapData {
  session: SessionInfo;
  info: ServerInfo;
  conversations: ConversationSummary[] | null;
  documents: DocumentRecord[] | null;
}

// -------------------------------------------------------------- settings

export type SettingGroup = "answers" | "search" | "documents" | "accounts";
export type SettingValue = string | number | boolean;

/** One setting an administrator can change, from GET /admin/settings. */
export interface SettingField {
  key: string;
  group: SettingGroup;
  type: "bool" | "int" | "float" | "choice";
  label: string;
  help: string;
  unit?: string;
  min?: number;
  max?: number;
  step?: number;
  choices?: Array<{ value: string; label: string }>;
  value: SettingValue;
  default: SettingValue;
  changed: boolean;
  updated_at: string | null;
  updated_by: string | null;
}

export interface AdminOverview {
  documents: number;
  documents_ready: number;
  sections: number;
  conversations: number;
  questions: number;
  users: number;
  models: {
    gemini: string | null;
    gemini_lite: string | null;
    groq: string | null;
    embedding: string;
    reranker: string;
  };
  auth_enabled: boolean;
}

export interface FeedbackSummary {
  helpful: number;
  not_helpful: number;
  recent_not_helpful: Array<{
    message_id: string;
    conversation_id: string;
    question: string | null;
    answer: string;
    feedback: string | null;
    created_at: string;
  }>;
}
