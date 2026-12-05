import {
  AdminFeedbackItem,
  AdminStatsOut,
  CitationItem,
  ClosestPassage,
  ConversationSummary,
  DocumentItem,
  PackageInfo,
  UserInfo,
  UserRole,
  UserStatus,
} from "./types";

function authHeaders(token: string, extra?: Record<string, string>): Record<string, string> {
  return {
    Authorization: `Bearer ${token}`,
    ...(extra ?? {}),
  };
}

export async function apiJson<T>(
  path: string,
  token: string,
  init?: RequestInit
): Promise<T> {
  const res = await fetch(path, {
    cache: "no-store",
    ...init,
    headers: authHeaders(token, (init?.headers as Record<string, string>) ?? {}),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? `Request failed (${res.status})`);
  }
  return res.json();
}

export async function fetchDocuments(token: string, isAdmin: boolean): Promise<DocumentItem[]> {
  return apiJson<DocumentItem[]>(
    isAdmin ? "/api/admin/documents" : "/api/documents",
    token
  );
}

export async function fetchConversations(token: string): Promise<ConversationSummary[]> {
  return apiJson<ConversationSummary[]>("/api/conversations", token);
}

export async function deleteConversation(
  token: string,
  conversationId: number
): Promise<{ deleted: boolean; id: number }> {
  return apiJson<{ deleted: boolean; id: number }>(
    `/api/conversations/${conversationId}`,
    token,
    { method: "DELETE" }
  );
}

export async function clearConversations(
  token: string
): Promise<{ deleted_count: number }> {
  return apiJson<{ deleted_count: number }>("/api/conversations", token, {
    method: "DELETE",
  });
}

export async function fetchConversationMessages(
  token: string,
  conversationId: number
): Promise<{
  id: number;
  as_on_date: string | null;
  messages: Array<{
    id: number;
    role: "user" | "assistant";
    content: string;
    citations: CitationItem[] | null;
  }>;
}> {
  return apiJson(`/api/conversations/${conversationId}`, token);
}

export async function submitFeedback(
  token: string,
  messageId: number,
  thumbs: "up" | "down",
  comment: string
): Promise<void> {
  await apiJson(`/api/messages/${messageId}/feedback`, token, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ thumbs, comment: comment || null }),
  });
}

export async function fetchAdminFeedback(token: string): Promise<AdminFeedbackItem[]> {
  return apiJson<AdminFeedbackItem[]>("/api/admin/feedback", token);
}

export async function fetchAdminStats(token: string): Promise<AdminStatsOut> {
  return apiJson<AdminStatsOut>("/api/admin/stats", token);
}

export async function signupAccount(payload: {
  full_name: string;
  email: string;
  password: string;
}): Promise<{ message: string }> {
  const res = await fetch("/api/auth/signup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? `Signup failed (${res.status})`);
  }
  return res.json();
}

export async function changePassword(
  token: string,
  current_password: string,
  new_password: string
): Promise<UserInfo> {
  return apiJson<UserInfo>("/api/auth/change-password", token, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ current_password, new_password }),
  });
}

export async function fetchAdminPackages(token: string): Promise<PackageInfo[]> {
  return apiJson<PackageInfo[]>("/api/admin/packages", token);
}

export async function fetchAdminUsers(
  token: string,
  params?: { status?: UserStatus; q?: string }
): Promise<UserInfo[]> {
  const sp = new URLSearchParams();
  if (params?.status) sp.set("status", params.status);
  if (params?.q?.trim()) sp.set("q", params.q.trim());
  const qs = sp.toString();
  return apiJson<UserInfo[]>(`/api/admin/users${qs ? `?${qs}` : ""}`, token);
}

export async function createAdminUser(
  token: string,
  payload: {
    full_name: string;
    email: string;
    role: UserRole;
    packages: string[];
    temporary_password: string;
  }
): Promise<UserInfo> {
  return apiJson<UserInfo>("/api/admin/users", token, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function updateAdminUser(
  token: string,
  userId: number,
  payload: {
    full_name?: string;
    role?: UserRole;
    packages?: string[];
    status?: UserStatus;
  }
): Promise<UserInfo> {
  return apiJson<UserInfo>(`/api/admin/users/${userId}`, token, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function approveAdminUser(
  token: string,
  userId: number,
  payload: { role: UserRole; packages: string[] }
): Promise<UserInfo> {
  return apiJson<UserInfo>(`/api/admin/users/${userId}/approve`, token, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function resetAdminUserPassword(
  token: string,
  userId: number,
  temporary_password: string
): Promise<UserInfo> {
  return apiJson<UserInfo>(`/api/admin/users/${userId}/reset-password`, token, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ temporary_password }),
  });
}

export interface StreamCallbacks {
  onToken: (delta: string) => void;
  onCitations: (payload: {
    citations: CitationItem[];
    closest_passages: ClosestPassage[];
    validated_answer?: string;
  }) => void;
  onDone: (payload: {
    conversation_id: number;
    message_id: number;
    no_answer: boolean;
    latency_ms: number;
  }) => void;
  onError: (detail: string) => void;
}

export async function streamChat(
  token: string,
  body: { question: string; conversation_id: number | null; as_on_date: string | null },
  callbacks: StreamCallbacks
): Promise<void> {
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: authHeaders(token, { "Content-Type": "application/json" }),
    body: JSON.stringify(body),
  });
  if (!res.ok || !res.body) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? `Chat request failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIndex = buffer.indexOf("\n\n");
    while (sepIndex !== -1) {
      const rawEvent = buffer.slice(0, sepIndex).trim();
      buffer = buffer.slice(sepIndex + 2);
      if (rawEvent) {
        let eventType = "message";
        let dataLine = "{}";
        for (const line of rawEvent.split("\n")) {
          if (line.startsWith("event:")) eventType = line.slice(6).trim();
          else if (line.startsWith("data:")) dataLine = line.slice(5).trim();
        }
        const parsed = JSON.parse(dataLine);
        if (eventType === "token") callbacks.onToken(parsed.delta ?? "");
        else if (eventType === "citations") callbacks.onCitations(parsed);
        else if (eventType === "done") callbacks.onDone(parsed);
        else if (eventType === "error") callbacks.onError(parsed.detail ?? "Stream error");
      }
      sepIndex = buffer.indexOf("\n\n");
    }
  }
}
