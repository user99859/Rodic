export interface PackageInfo {
  id: number;
  code: string;
  name: string;
}

export type UserRole = "admin" | "engineer" | "head_office";
export type UserStatus = "pending" | "active" | "disabled";

export interface UserInfo {
  id: number;
  email: string;
  full_name: string;
  role: UserRole;
  status: UserStatus;
  must_change_password: boolean;
  created_at: string;
  last_login_at: string | null;
  packages: PackageInfo[];
}

export interface PageBBox {
  page: number;
  rects: [number, number, number, number][];
}

export interface CitationItem {
  label: string;
  document_id: number;
  doc_group_id: string;
  title: string;
  page: number;
  bboxes: PageBBox[];
  snippet: string;
}

export interface ClosestPassage {
  document_id: number;
  doc_group_id: string;
  title: string;
  page: number;
  snippet: string;
  bboxes: PageBBox[];
}

export interface ChatMessage {
  id?: number;
  role: "user" | "assistant";
  content: string;
  citations?: CitationItem[];
  closest_passages?: ClosestPassage[];
  no_answer?: boolean;
  latency_ms?: number;
  feedbackSent?: "up" | "down";
}

export interface ConversationSummary {
  id: number;
  as_on_date: string | null;
  created_at: string;
}

export interface DocumentItem {
  id: number;
  doc_group_id: string;
  version: number;
  title: string;
  doc_type: string;
  issue_date: string;
  effective_date: string;
  package_code: string;
  status: "queued" | "processing" | "ready" | "failed";
  fail_reason: string | null;
  is_current: boolean;
  created_at: string;
}

export interface AdminFeedbackItem {
  id: number;
  message_id: number;
  user_email: string;
  question_or_answer: string;
  thumbs: "up" | "down";
  comment: string | null;
  created_at: string;
}

export interface AdminStatsEntry {
  id: number;
  message_id: number;
  user_email: string;
  answer_preview: string;
  latency_ms: number;
  retrieval_ms: number;
  llm_ms: number;
  tokens_in: number;
  tokens_out: number;
  cost: number;
  created_at: string;
}

export interface AdminStatsOut {
  total_queries: number;
  avg_latency_ms: number;
  total_tokens_in: number;
  total_tokens_out: number;
  total_cost: number;
  entries: AdminStatsEntry[];
}

export interface ActivePdfTarget {
  document_id: number;
  title: string;
  page: number;
  bboxes: PageBBox[];
  snippet: string;
}
