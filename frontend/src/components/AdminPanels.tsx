import { useEffect, useState } from "react";
import { fetchAdminFeedback, fetchAdminStats } from "../api";
import { AdminFeedbackItem, AdminStatsOut } from "../types";

export function FeedbackPanel({ token }: { token: string }) {
  const [items, setItems] = useState<AdminFeedbackItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    fetchAdminFeedback(token)
      .then(setItems)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load feedback"))
      .finally(() => setLoading(false));
  }, [token]);

  return (
    <section className="card max-w-6xl w-full mx-auto">
      <h3 className="text-base font-bold text-slate-900 dark:text-slate-100 mb-3">
        User Answer Feedback
      </h3>

      {error && (
        <p className="error mb-3" role="alert">
          {error}
        </p>
      )}

      {loading ? (
        <div className="flex items-center justify-center gap-3 py-8">
          <div className="spinner" aria-label="Loading feedback" />
          <span className="muted">Loading user feedback...</span>
        </div>
      ) : items.length === 0 ? (
        <p className="muted text-center py-6">No feedback submitted yet.</p>
      ) : (
        <div className="overflow-x-auto max-w-full">
          <table className="data-table block md:table w-full">
            <thead className="hidden md:table-header-group">
              <tr>
                <th>User</th>
                <th>Rating</th>
                <th>Comment</th>
                <th>Answer Preview</th>
              </tr>
            </thead>
            <tbody className="flex flex-col gap-3 md:table-row-group">
              {items.map((f) => (
                <tr
                  key={f.id}
                  className="flex flex-col gap-2 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3.5 md:table-row md:rounded-none md:border-0 md:bg-transparent md:dark:bg-transparent md:p-0"
                >
                  <td className="block md:table-cell !p-0 md:!px-3 md:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 font-semibold text-slate-900 dark:text-slate-100 whitespace-nowrap">
                    {f.user_email}
                  </td>
                  <td className="block md:table-cell !p-0 md:!px-3 md:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 whitespace-nowrap">
                    <span className={`status-pill ${f.thumbs === "up" ? "ready" : "failed"}`}>
                      {f.thumbs === "up" ? "👍 Up" : "👎 Down"}
                    </span>
                  </td>
                  <td className="block md:table-cell !p-0 md:!px-3 md:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 text-xs md:text-sm break-words">
                    <span className="md:hidden font-semibold text-slate-600 dark:text-slate-400 mr-1.5">
                      Comment:
                    </span>
                    {f.comment ?? "—"}
                  </td>
                  <td className="block md:table-cell !p-0 md:!px-3 md:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 md:min-w-[240px] text-xs md:text-sm text-slate-600 dark:text-slate-400 break-words">
                    {f.question_or_answer}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function StatsPanel({ token }: { token: string }) {
  const [stats, setStats] = useState<AdminStatsOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchAdminStats(token)
      .then(setStats)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load stats"));
  }, [token]);

  if (error) {
    return (
      <div className="card max-w-6xl w-full mx-auto" role="alert">
        <p className="error m-0">{error}</p>
      </div>
    );
  }
  if (!stats) {
    return (
      <div className="card max-w-6xl w-full mx-auto flex items-center justify-center gap-3 py-8">
        <div className="spinner" aria-label="Loading query stats" />
        <span className="muted">Loading query stats...</span>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4 max-w-6xl w-full mx-auto min-w-0">
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="card flex flex-col gap-1">
          <span className="muted text-xs uppercase tracking-wider font-semibold">Total Queries</span>
          <strong className="text-xl font-bold text-slate-900 dark:text-slate-100">
            {stats.total_queries}
          </strong>
        </div>
        <div className="card flex flex-col gap-1">
          <span className="muted text-xs uppercase tracking-wider font-semibold">Avg Latency</span>
          <strong className="text-xl font-bold text-slate-900 dark:text-slate-100">
            {stats.avg_latency_ms} ms
          </strong>
        </div>
        <div className="card flex flex-col gap-1">
          <span className="muted text-xs uppercase tracking-wider font-semibold">
            Total Tokens (In / Out)
          </span>
          <strong className="text-xl font-bold text-slate-900 dark:text-slate-100">
            {stats.total_tokens_in} / {stats.total_tokens_out}
          </strong>
        </div>
        <div className="card flex flex-col gap-1">
          <span className="muted text-xs uppercase tracking-wider font-semibold">Total Cost</span>
          <strong className="text-xl font-bold text-slate-900 dark:text-slate-100">
            ${stats.total_cost.toFixed(6)}
          </strong>
        </div>
      </section>

      <section className="card">
        <h3 className="text-base font-bold text-slate-900 dark:text-slate-100 mb-3">
          Recent Answers (query_log)
        </h3>
        {stats.entries.length === 0 ? (
          <p className="muted text-center py-6">No queries logged yet.</p>
        ) : (
          <div className="overflow-x-auto max-w-full">
            <table className="data-table">
              <thead>
                <tr>
                  <th>User</th>
                  <th>Latency</th>
                  <th>Retrieval / LLM</th>
                  <th>Tokens In/Out</th>
                  <th>Cost</th>
                  <th>Answer</th>
                </tr>
              </thead>
              <tbody>
                {stats.entries.map((e) => (
                  <tr key={e.id}>
                    <td className="whitespace-nowrap">{e.user_email}</td>
                    <td className="whitespace-nowrap">{e.latency_ms} ms</td>
                    <td className="whitespace-nowrap">
                      {e.retrieval_ms} / {e.llm_ms} ms
                    </td>
                    <td className="whitespace-nowrap">
                      {e.tokens_in} / {e.tokens_out}
                    </td>
                    <td className="whitespace-nowrap">${e.cost.toFixed(6)}</td>
                    <td className="min-w-[220px]">{e.answer_preview}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
