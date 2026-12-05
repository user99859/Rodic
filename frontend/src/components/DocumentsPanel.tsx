import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { fetchDocuments } from "../api";
import { ActivePdfTarget, DocumentItem } from "../types";

interface DocumentsPanelProps {
  token: string;
  isAdmin: boolean;
  onSelectPdf: (target: ActivePdfTarget) => void;
}

export default function DocumentsPanel({ token, isAdmin, onSelectPdf }: DocumentsPanelProps) {
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<boolean>(false);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [initialLoading, setInitialLoading] = useState<boolean>(true);
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string | null>(null);

  const reqSeqRef = useRef<number>(0);
  const uploadInputRef = useRef<HTMLInputElement | null>(null);
  const replaceInputRef = useRef<HTMLInputElement | null>(null);

  // Upload form state
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState<string>("");
  const [docType, setDocType] = useState<string>("spec");
  const [issueDate, setIssueDate] = useState<string>("2025-10-01");
  const [effectiveDate, setEffectiveDate] = useState<string>("2025-10-01");
  const [packageCode, setPackageCode] = useState<string>("all");
  const [targetGroupId, setTargetGroupId] = useState<string>("");
  const [targetClause, setTargetClause] = useState<string>("");
  const [changeSummary, setChangeSummary] = useState<string>("");

  // Replace state
  const [replaceTarget, setReplaceTarget] = useState<DocumentItem | null>(null);
  const [replaceFile, setReplaceFile] = useState<File | null>(null);

  const loadDocs = useCallback(
    async (showSpinner: boolean = true) => {
      const seq = ++reqSeqRef.current;
      if (showSpinner) setRefreshing(true);
      setError(null);
      try {
        const list = await fetchDocuments(token, isAdmin);
        if (seq !== reqSeqRef.current) return;
        setDocs(list);
        setLastRefreshedAt(new Date().toLocaleTimeString());
      } catch (err) {
        if (seq !== reqSeqRef.current) return;
        setError(err instanceof Error ? err.message : "Failed to load documents");
      } finally {
        if (seq === reqSeqRef.current) {
          setRefreshing(false);
          setInitialLoading(false);
        }
      }
    },
    [token, isAdmin]
  );

  useEffect(() => {
    setInitialLoading(true);
    loadDocs(true);
  }, [loadDocs]);

  const hasPending = docs.some((d) => d.status === "queued" || d.status === "processing");

  // Auto-poll every 3s while any document is queued or processing; stop once all settle
  useEffect(() => {
    if (!hasPending) return;
    const timer = setInterval(() => {
      loadDocs(false);
    }, 3000);
    return () => clearInterval(timer);
  }, [hasPending, loadDocs]);

  async function handleUpload(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setError(null);
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      if (title.trim()) form.append("title", title.trim());
      form.append("doc_type", docType);
      form.append("issue_date", issueDate);
      form.append("effective_date", effectiveDate);
      form.append("package_code", packageCode);
      if (docType === "circular") {
        form.append("target_doc_group_id", targetGroupId);
        form.append("target_clause", targetClause);
        if (changeSummary.trim()) form.append("change_summary", changeSummary.trim());
      }
      const res = await fetch("/api/documents/upload", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: form,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail ?? "Upload failed");
      }
      setFile(null);
      setTitle("");
      if (uploadInputRef.current) uploadInputRef.current.value = "";
      await loadDocs(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleReplace(e: FormEvent) {
    e.preventDefault();
    if (!replaceTarget || !replaceFile) return;
    setError(null);
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", replaceFile);
      const res = await fetch(`/api/documents/${replaceTarget.doc_group_id}/replace`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: form,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail ?? "Replace failed");
      }
      setReplaceTarget(null);
      setReplaceFile(null);
      if (replaceInputRef.current) replaceInputRef.current.value = "";
      await loadDocs(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Replace failed");
    } finally {
      setBusy(false);
    }
  }

  const currentGroups = Array.from(
    new Map(docs.filter((d) => d.is_current).map((d) => [d.doc_group_id, d])).values()
  );

  return (
    <div className="flex flex-col gap-4 max-w-6xl w-full mx-auto min-w-0">
      {isAdmin && (
        <section className="card">
          <h3 className="text-base font-bold text-slate-900 dark:text-slate-100 mb-3">
            Upload New Project PDF
          </h3>
          <form
            onSubmit={handleUpload}
            className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 items-end"
          >
            <label className="field-label min-w-0">
              PDF File
              <input
                ref={uploadInputRef}
                type="file"
                className="input-field file:mr-2 file:py-1 file:px-2 file:rounded file:border-0 file:text-xs file:font-semibold file:bg-slate-100 file:text-slate-800 dark:file:bg-slate-800 dark:file:text-slate-200"
                accept=".pdf,application/pdf"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                required
              />
            </label>
            <label className="field-label min-w-0">
              Title
              <input
                type="text"
                className="input-field"
                placeholder="Optional (defaults to filename)"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            <label className="field-label min-w-0">
              Document Type
              <select
                className="input-field"
                value={docType}
                onChange={(e) => setDocType(e.target.value)}
              >
                <option value="contract">contract</option>
                <option value="spec">spec</option>
                <option value="quality_manual">quality_manual</option>
                <option value="circular">circular</option>
                <option value="minutes">minutes</option>
                <option value="other">other</option>
              </select>
            </label>
            <label className="field-label min-w-0">
              Package
              <select
                className="input-field"
                value={packageCode}
                onChange={(e) => setPackageCode(e.target.value)}
              >
                <option value="all">all</option>
                <option value="PKG-1">PKG-1</option>
                <option value="PKG-2">PKG-2</option>
              </select>
            </label>
            <label className="field-label min-w-0">
              Issue Date
              <input
                type="date"
                className="input-field"
                value={issueDate}
                onChange={(e) => setIssueDate(e.target.value)}
                required
              />
            </label>
            <label className="field-label min-w-0">
              Effective Date
              <input
                type="date"
                className="input-field"
                value={effectiveDate}
                onChange={(e) => setEffectiveDate(e.target.value)}
                required
              />
            </label>

            {docType === "circular" && (
              <>
                <label className="field-label min-w-0">
                  Amends Document
                  <select
                    className="input-field"
                    value={targetGroupId}
                    onChange={(e) => setTargetGroupId(e.target.value)}
                    required
                  >
                    <option value="">Select target document...</option>
                    {currentGroups.map((g) => (
                      <option key={g.doc_group_id} value={g.doc_group_id}>
                        {g.title} ({g.doc_group_id})
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field-label min-w-0">
                  Amends Clause (e.g. 4.12.3)
                  <input
                    type="text"
                    className="input-field"
                    value={targetClause}
                    onChange={(e) => setTargetClause(e.target.value)}
                    required
                  />
                </label>
                <label className="field-label md:col-span-2 lg:col-span-2 min-w-0">
                  Change Summary
                  <input
                    type="text"
                    className="input-field"
                    value={changeSummary}
                    onChange={(e) => setChangeSummary(e.target.value)}
                  />
                </label>
              </>
            )}

            <div>
              <button type="submit" className="btn-primary w-full md:w-auto" disabled={busy || !file}>
                {busy ? "Uploading..." : "Upload & Queue"}
              </button>
            </div>
          </form>
        </section>
      )}

      {replaceTarget && (
        <section className="card border-amber-400 bg-amber-50 dark:bg-amber-950/30 dark:border-amber-700">
          <h4 className="text-sm font-bold text-slate-900 dark:text-slate-100 mb-3">
            Replace &quot;{replaceTarget.title}&quot; ({replaceTarget.doc_group_id}, currently v
            {replaceTarget.version})
          </h4>
          <form onSubmit={handleReplace} className="flex flex-col sm:flex-row flex-wrap gap-2.5 sm:items-center">
            <input
              ref={replaceInputRef}
              type="file"
              className="input-field sm:flex-1"
              accept=".pdf,application/pdf"
              onChange={(e) => setReplaceFile(e.target.files?.[0] ?? null)}
              required
            />
            <button type="submit" className="btn-primary" disabled={busy || !replaceFile}>
              Upload Version {replaceTarget.version + 1}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setReplaceTarget(null);
                setReplaceFile(null);
                if (replaceInputRef.current) replaceInputRef.current.value = "";
              }}
            >
              Cancel
            </button>
          </form>
        </section>
      )}

      {error && (
        <div className="card border-red-300 bg-red-50 dark:bg-red-950/30 dark:border-red-800" role="alert">
          <p className="error m-0">{error}</p>
        </div>
      )}

      <section className="card">
        <div className="flex flex-wrap justify-between items-start sm:items-center gap-3 mb-4">
          <div className="min-w-0">
            <h3 className="text-base font-bold text-slate-900 dark:text-slate-100 m-0">
              {isAdmin ? "All Document Versions & Indexing Status" : "Permitted Project Documents"}
            </h3>
            <span className="muted text-xs block mt-0.5">
              {hasPending
                ? "Auto-polling every 3s while indexing runs..."
                : lastRefreshedAt
                ? `Updated ${lastRefreshedAt}`
                : ""}
            </span>
          </div>
          <button
            type="button"
            className="btn-secondary refresh-btn shrink-0"
            disabled={refreshing}
            onClick={() => loadDocs(true)}
          >
            {refreshing && <span className="btn-spinner" aria-hidden="true" />}
            {refreshing ? "Refreshing..." : "Refresh"}
          </button>
        </div>

        {initialLoading && docs.length === 0 ? (
          <div className="flex items-center justify-center gap-3 py-8">
            <div className="spinner" aria-label="Loading documents" />
            <span className="muted">Loading project documents...</span>
          </div>
        ) : docs.length === 0 ? (
          <p className="muted text-center py-6">No documents available for your account.</p>
        ) : (
          <div className="overflow-x-auto max-w-full">
            {/* Responsive card layout below md (< 768px), native table on desktop (md:table) */}
            <table className="data-table block md:table w-full md:text-xs lg:text-sm">
              <thead className="hidden md:table-header-group">
                <tr>
                  <th>Title</th>
                  <th>Type</th>
                  <th>Package</th>
                  <th>Ver</th>
                  <th>Effective</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody className="flex flex-col gap-3 md:table-row-group">
                {docs.map((d) => (
                  <tr
                    key={d.id}
                    className="flex flex-col gap-2 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3.5 md:table-row md:rounded-none md:border-0 md:bg-transparent md:dark:bg-transparent md:p-0"
                  >
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800">
                      <strong className="text-slate-900 dark:text-slate-100 break-words">
                        {d.title}
                      </strong>
                      {d.status === "failed" && (
                        <div className="error small-txt fail-reason mt-1">
                          {d.fail_reason || "Indexing failed"}
                        </div>
                      )}
                    </td>
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 whitespace-nowrap text-xs md:text-xs lg:text-sm">
                      <span className="md:hidden font-semibold text-slate-600 dark:text-slate-400 mr-1.5">
                        Type:
                      </span>
                      {d.doc_type}
                    </td>
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 whitespace-nowrap text-xs md:text-xs lg:text-sm">
                      <span className="md:hidden font-semibold text-slate-600 dark:text-slate-400 mr-1.5">
                        Package:
                      </span>
                      {d.package_code}
                    </td>
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 whitespace-nowrap text-xs md:text-xs lg:text-sm">
                      <span className="md:hidden font-semibold text-slate-600 dark:text-slate-400 mr-1.5">
                        Version:
                      </span>
                      v{d.version} {d.is_current ? "(current)" : ""}
                    </td>
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 whitespace-nowrap text-xs md:text-xs lg:text-sm">
                      <span className="md:hidden font-semibold text-slate-600 dark:text-slate-400 mr-1.5">
                        Effective:
                      </span>
                      {d.effective_date}
                    </td>
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800">
                      <span className={`status-pill ${d.status}`}>{d.status}</span>
                    </td>
                    <td className="block md:table-cell !p-0 pt-1 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800">
                      <div className="flex flex-wrap md:flex-nowrap items-center gap-1.5 lg:gap-2">
                        {d.is_current && (
                          <button
                            type="button"
                            className="btn-secondary flex-1 md:flex-none whitespace-nowrap md:text-xs lg:text-sm md:px-2 lg:px-3"
                            onClick={() =>
                              onSelectPdf({
                                document_id: d.id,
                                title: d.title,
                                page: 1,
                                bboxes: [],
                                snippet: "",
                              })
                            }
                          >
                            View PDF
                          </button>
                        )}
                        {isAdmin && d.is_current && (
                          <button
                            type="button"
                            className="btn-primary flex-1 md:flex-none whitespace-nowrap md:text-xs lg:text-sm md:px-2 lg:px-3"
                            onClick={() => setReplaceTarget(d)}
                          >
                            Replace
                          </button>
                        )}
                      </div>
                    </td>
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
