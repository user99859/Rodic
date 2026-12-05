import { FormEvent, useEffect, useState } from "react";
import {
  clearConversations,
  deleteConversation,
  fetchConversationMessages,
  fetchConversations,
  streamChat,
  submitFeedback,
} from "../api";
import {
  ActivePdfTarget,
  ChatMessage,
  ConversationSummary,
} from "../types";
import MarkdownAnswer from "./MarkdownAnswer";

interface ChatPanelProps {
  token: string;
  onSelectPdf: (target: ActivePdfTarget) => void;
  drawerOpen: boolean;
  onCloseDrawer: () => void;
}

export default function ChatPanel({
  token,
  onSelectPdf,
  drawerOpen,
  onCloseDrawer,
}: ChatPanelProps) {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [loadingConvs, setLoadingConvs] = useState<boolean>(true);
  const [loadingMessages, setLoadingMessages] = useState<boolean>(false);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [asOnDate, setAsOnDate] = useState<string>("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState<string>("");
  const [streaming, setStreaming] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [commentByMsg, setCommentByMsg] = useState<Record<number, string>>({});
  const [confirmTarget, setConfirmTarget] = useState<
    null | { kind: "single"; id: number } | { kind: "all" }
  >(null);
  const [deleting, setDeleting] = useState<boolean>(false);

  async function loadConversations() {
    try {
      const list = await fetchConversations(token);
      setConversations(list);
    } catch {
      // Ignore sidebar load errors silently
    } finally {
      setLoadingConvs(false);
    }
  }

  useEffect(() => {
    setLoadingConvs(true);
    loadConversations();
  }, [token]);

  async function openConversation(convId: number) {
    setError(null);
    setLoadingMessages(true);
    onCloseDrawer();
    try {
      const detail = await fetchConversationMessages(token, convId);
      setConversationId(detail.id);
      setAsOnDate(detail.as_on_date ?? "");
      setMessages(
        detail.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          citations: m.citations ?? [],
          no_answer: m.content.trim().startsWith("I could not find this in the documents"),
        }))
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load conversation");
    } finally {
      setLoadingMessages(false);
    }
  }

  function startNewChat() {
    setConversationId(null);
    setMessages([]);
    setError(null);
    onCloseDrawer();
  }

  async function handleConfirmDelete() {
    if (!confirmTarget || deleting) return;
    setDeleting(true);
    setError(null);
    try {
      if (confirmTarget.kind === "single") {
        const targetId = confirmTarget.id;
        await deleteConversation(token, targetId);
        setConversations((prev) => prev.filter((c) => c.id !== targetId));
        if (conversationId === targetId) {
          startNewChat();
        }
      } else {
        await clearConversations(token);
        setConversations([]);
        startNewChat();
      }
      setConfirmTarget(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete conversation");
      setConfirmTarget(null);
    } finally {
      setDeleting(false);
    }
  }

  async function handleSend(e: FormEvent) {
    e.preventDefault();
    const q = input.trim();
    if (!q || streaming) return;

    setError(null);
    setInput("");
    setStreaming(true);

    setMessages((prev) => [
      ...prev,
      { role: "user", content: q },
      { role: "assistant", content: "", citations: [], closest_passages: [] },
    ]);

    try {
      await streamChat(
        token,
        {
          question: q,
          conversation_id: conversationId,
          as_on_date: asOnDate || null,
        },
        {
          onToken: (delta) => {
            setMessages((prev) => {
              const copy = [...prev];
              const last = copy[copy.length - 1];
              copy[copy.length - 1] = { ...last, content: last.content + delta };
              return copy;
            });
          },
          onCitations: (payload) => {
            setMessages((prev) => {
              const copy = [...prev];
              const last = copy[copy.length - 1];
              copy[copy.length - 1] = {
                ...last,
                content: payload.validated_answer ?? last.content,
                citations: payload.citations ?? [],
                closest_passages: payload.closest_passages ?? [],
              };
              return copy;
            });
          },
          onDone: (payload) => {
            setConversationId(payload.conversation_id);
            setMessages((prev) => {
              const copy = [...prev];
              const last = copy[copy.length - 1];
              copy[copy.length - 1] = {
                ...last,
                id: payload.message_id,
                no_answer: payload.no_answer,
                latency_ms: payload.latency_ms,
              };
              return copy;
            });
            loadConversations();
          },
          onError: (detail) => setError(detail),
        }
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send message");
    } finally {
      setStreaming(false);
    }
  }

  async function handleFeedback(msgIdx: number, messageId: number, thumbs: "up" | "down") {
    const comment = commentByMsg[messageId] ?? "";
    await submitFeedback(token, messageId, thumbs, comment);
    setMessages((prev) => {
      const copy = [...prev];
      copy[msgIdx] = { ...copy[msgIdx], feedbackSent: thumbs };
      return copy;
    });
  }

  return (
    <div className="chat-layout relative flex-1 min-h-0 flex gap-0 md:gap-4 min-w-0 overflow-hidden">
      {drawerOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-900/50 backdrop-blur-[1px] md:hidden"
          onClick={onCloseDrawer}
          aria-hidden="true"
        />
      )}

      <aside
        aria-label="Conversation history"
        className={`chat-sidebar fixed inset-y-0 left-0 z-40 w-72 max-w-[85vw] transform transition-transform duration-200 ease-out md:static md:translate-x-0 md:w-56 lg:w-64 shrink-0 bg-white dark:bg-slate-900 border-r md:border border-slate-200 dark:border-slate-800 md:rounded-xl md:shadow-sm p-3 flex flex-col gap-3 overflow-y-auto ${
          drawerOpen ? "translate-x-0" : "-translate-x-full md:translate-x-0"
        }`}
      >
        <div className="flex items-center justify-between gap-2 md:hidden pb-2 border-b border-slate-200 dark:border-slate-800">
          <span className="text-sm font-bold text-slate-900 dark:text-slate-100">
            Conversations
          </span>
          <button
            type="button"
            className="btn-secondary min-w-[44px] min-h-[44px] px-2.5"
            aria-label="Close menu"
            onClick={onCloseDrawer}
          >
            ✕
          </button>
        </div>

        <button type="button" className="btn-primary w-full" onClick={startNewChat}>
          + New Chat
        </button>

        <label className="field-label pt-3 border-t border-slate-200 dark:border-slate-800">
          As-on date (optional)
          <input
            type="date"
            className="input-field"
            value={asOnDate}
            onChange={(e) => setAsOnDate(e.target.value)}
          />
          {asOnDate && (
            <button
              type="button"
              className="btn-secondary w-full mt-1"
              onClick={() => setAsOnDate("")}
            >
              Clear date
            </button>
          )}
        </label>

        <div className="conv-list flex flex-col gap-1.5 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 m-0">
              Recent Chats
            </h4>
            {conversations.length > 0 && (
              <button
                type="button"
                className="min-h-[44px] md:min-h-[32px] px-2 py-1 text-xs font-semibold text-red-700 hover:text-red-800 dark:text-red-400 dark:hover:text-red-300 bg-transparent rounded-md whitespace-nowrap cursor-pointer"
                onClick={() => setConfirmTarget({ kind: "all" })}
                disabled={streaming || deleting}
              >
                Clear all chats
              </button>
            )}
          </div>

          {loadingConvs && (
            <div className="flex items-center gap-2 py-2 muted text-xs">
              <span className="btn-spinner" aria-hidden="true" />
              <span>Loading history...</span>
            </div>
          )}

          {!loadingConvs && conversations.length === 0 && (
            <p className="muted text-xs py-1">No saved conversations yet.</p>
          )}

          {conversations.map((c) => {
            const isActive = c.id === conversationId;
            return (
              <div
                key={c.id}
                className={`conv-row flex items-center gap-1 rounded-lg border transition-colors ${
                  isActive
                    ? "active bg-blue-50 border-blue-300 dark:bg-blue-950/60 dark:border-blue-700"
                    : "bg-slate-50 border-slate-200 hover:bg-slate-100 dark:bg-slate-800/60 dark:border-slate-700/80 dark:hover:bg-slate-800"
                }`}
              >
                <button
                  type="button"
                  className={`conv-item flex-1 min-w-0 min-h-[44px] md:min-h-[38px] text-left px-2.5 py-2 text-sm font-medium bg-transparent truncate cursor-pointer ${
                    isActive
                      ? "active text-blue-800 dark:text-blue-200"
                      : "text-slate-800 dark:text-slate-200"
                  }`}
                  onClick={() => openConversation(c.id)}
                >
                  Chat #{c.id} {c.as_on_date ? `(${c.as_on_date})` : ""}
                </button>
                <button
                  type="button"
                  className="conv-delete-btn inline-flex items-center justify-center min-w-[44px] min-h-[44px] md:min-w-[36px] md:min-h-[36px] shrink-0 rounded-md bg-transparent text-slate-500 hover:bg-red-100 hover:text-red-700 dark:text-slate-400 dark:hover:bg-red-950/70 dark:hover:text-red-300 cursor-pointer"
                  title={`Delete Chat #${c.id}`}
                  aria-label={`Delete Chat #${c.id}`}
                  disabled={streaming || deleting}
                  onClick={(e) => {
                    e.stopPropagation();
                    setConfirmTarget({ kind: "single", id: c.id });
                  }}
                >
                  <svg
                    width="16"
                    height="16"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <polyline points="3 6 5 6 21 6" />
                    <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                    <path d="M10 11v6" />
                    <path d="M14 11v6" />
                    <path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
                  </svg>
                </button>
              </div>
            );
          })}
        </div>

        {confirmTarget && (
          <div
            className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4"
            role="dialog"
            aria-modal="true"
          >
            <div className="card w-full max-w-sm shadow-xl">
              <h4 className="text-base font-bold text-slate-900 dark:text-slate-100 mb-1.5">
                {confirmTarget.kind === "single"
                  ? `Delete Chat #${confirmTarget.id}?`
                  : "Clear all chats?"}
              </h4>
              <p className="muted mb-4">
                {confirmTarget.kind === "single"
                  ? "This will remove the conversation from your chat history."
                  : "This will remove all conversations from your chat history."}
              </p>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setConfirmTarget(null)}
                  disabled={deleting}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn-danger"
                  onClick={handleConfirmDelete}
                  disabled={deleting}
                >
                  {deleting
                    ? "Deleting..."
                    : confirmTarget.kind === "single"
                    ? "Delete"
                    : "Clear All"}
                </button>
              </div>
            </div>
          </div>
        )}
      </aside>

      <section className="chat-main flex-1 min-w-0 min-h-0 flex flex-col bg-white dark:bg-slate-900 md:rounded-xl md:border border-slate-200 dark:border-slate-800 md:shadow-sm overflow-hidden">
        <div className="messages-scroll flex-1 min-h-0 overflow-y-auto px-3 py-4 sm:px-6">
          <div className="messages-inner w-full max-w-[720px] mx-auto flex flex-col gap-3.5 min-w-0">
            {loadingMessages && (
              <div className="card flex items-center justify-center gap-3 py-8">
                <div className="spinner" aria-label="Loading conversation" />
                <span className="muted">Loading conversation...</span>
              </div>
            )}

            {!loadingMessages && messages.length === 0 && (
              <div className="empty-state my-10 mx-auto max-w-lg text-center px-2">
                <h3 className="text-lg font-bold text-slate-900 dark:text-slate-100 mb-2">
                  Ask a question about the road project documents
                </h3>
                <p className="muted">
                  Try: &quot;What does clause 4.12.3 say about WMM compaction?&quot;,
                  &quot;What is the M40 minimum cement content?&quot;, or
                  &quot;At what depth was bedrock found in Borehole BH-07?&quot;
                </p>
              </div>
            )}

            {!loadingMessages &&
              messages.map((m, idx) => {
                const isNoAnswer =
                  m.role === "assistant" &&
                  (Boolean(m.no_answer) ||
                    m.content.trim().startsWith("I could not find this in the documents"));
                const isMessageStreaming = streaming && idx === messages.length - 1;
                return (
                  <div
                    key={idx}
                    className={`msg-bubble ${m.role} ${
                      isNoAnswer ? "no-answer" : ""
                    } rounded-xl border p-3.5 sm:p-4 min-w-0 ${
                      m.role === "user"
                        ? "self-end max-w-[92%] sm:max-w-[85%] bg-blue-50 border-blue-200 text-slate-900 dark:bg-blue-950/50 dark:border-blue-800 dark:text-slate-100"
                        : isNoAnswer
                        ? "self-start w-full"
                        : "self-start w-full bg-white border-slate-200 dark:bg-slate-900 dark:border-slate-800"
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-2 text-xs font-bold text-slate-600 dark:text-slate-400 mb-1.5">
                      <span>{m.role === "user" ? "You" : "Project Assistant"}</span>
                      {isNoAnswer && (
                        <span className="no-answer-badge">Not found in documents</span>
                      )}
                      {m.latency_ms !== undefined && (
                        <span className="font-normal">· {m.latency_ms} ms</span>
                      )}
                    </div>

                    <div className="msg-text min-w-0">
                      {m.role === "assistant" ? (
                        <MarkdownAnswer
                          content={m.content || "..."}
                          citations={m.citations ?? []}
                          onSelectCitation={onSelectPdf}
                          isStreaming={isMessageStreaming}
                        />
                      ) : (
                        <p className="text-sm leading-relaxed break-words m-0">{m.content}</p>
                      )}
                    </div>

                    {m.citations && m.citations.length > 0 && (
                      <div className="cite-list mt-3 flex flex-col gap-1.5">
                        {m.citations.map((c) => (
                          <button
                            key={c.label}
                            type="button"
                            className="cite-card"
                            onClick={() =>
                              onSelectPdf({
                                document_id: c.document_id,
                                title: c.title,
                                page: c.page,
                                bboxes: c.bboxes,
                                snippet: c.snippet,
                              })
                            }
                          >
                            <strong>[{c.label}]</strong> {c.title} — Page {c.page}
                          </button>
                        ))}
                      </div>
                    )}

                    {m.closest_passages && m.closest_passages.length > 0 && (
                      <div className="closest-box">
                        <div className="closest-title">
                          Closest permitted passages (for context)
                        </div>
                        {m.closest_passages.map((p, pIdx) => (
                          <button
                            key={pIdx}
                            type="button"
                            className="closest-card"
                            onClick={() =>
                              onSelectPdf({
                                document_id: p.document_id,
                                title: p.title,
                                page: p.page,
                                bboxes: p.bboxes,
                                snippet: p.snippet,
                              })
                            }
                          >
                            <div className="text-xs font-semibold mb-0.5">
                              {p.title} · Page {p.page}
                            </div>
                            <div className="text-xs text-slate-600 dark:text-slate-400 break-words">
                              {p.snippet.slice(0, 140)}...
                            </div>
                          </button>
                        ))}
                      </div>
                    )}

                    {m.role === "assistant" && m.id && (
                      <div className="mt-3 pt-2.5 border-t border-slate-200 dark:border-slate-800 flex flex-wrap items-center gap-2">
                        {m.feedbackSent ? (
                          <span className="muted text-xs">
                            Feedback saved ({m.feedbackSent === "up" ? "Thumbs Up" : "Thumbs Down"})
                          </span>
                        ) : (
                          <>
                            <input
                              type="text"
                              className="input-field flex-1 min-w-[160px]"
                              placeholder="Optional feedback comment..."
                              value={commentByMsg[m.id] ?? ""}
                              onChange={(e) =>
                                setCommentByMsg((prev) => ({ ...prev, [m.id!]: e.target.value }))
                              }
                            />
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                aria-label="Thumbs up"
                                className="btn-secondary min-w-[44px] min-h-[44px] md:min-h-[36px] px-3"
                                onClick={() => handleFeedback(idx, m.id!, "up")}
                              >
                                👍
                              </button>
                              <button
                                type="button"
                                aria-label="Thumbs down"
                                className="btn-secondary min-w-[44px] min-h-[44px] md:min-h-[36px] px-3"
                                onClick={() => handleFeedback(idx, m.id!, "down")}
                              >
                                👎
                              </button>
                            </div>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
          </div>
        </div>

        {error && (
          <div className="px-3 sm:px-6 pt-2 max-w-[720px] w-full mx-auto">
            <p className="error" role="alert">{error}</p>
          </div>
        )}

        <form
          onSubmit={handleSend}
          className="chat-input-bar sticky bottom-0 shrink-0 border-t border-slate-200 dark:border-slate-800 bg-slate-50/95 dark:bg-slate-900/95 px-3 py-2.5 sm:px-6"
          style={{ paddingBottom: "max(0.625rem, env(safe-area-inset-bottom))" }}
        >
          <div className="w-full max-w-[720px] mx-auto flex items-center gap-2">
            <input
              type="text"
              className="input-field flex-1 min-w-0 min-h-[44px]"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask a question (follow-ups like 'and for DBM?' work too)..."
              disabled={streaming}
            />
            <button
              type="submit"
              className="btn-primary min-w-[44px] min-h-[44px] shrink-0"
              disabled={streaming || !input.trim()}
            >
              {streaming ? "Answering..." : "Send"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
