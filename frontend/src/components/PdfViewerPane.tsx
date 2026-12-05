import { useEffect, useMemo, useRef, useState } from "react";
import { Document as PdfDocument, Page } from "react-pdf";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";
import "../pdfWorker";
import { ActivePdfTarget } from "../types";

interface PdfViewerPaneProps {
  token: string;
  target: ActivePdfTarget;
  onClose: () => void;
}

export default function PdfViewerPane({ token, target, onClose }: PdfViewerPaneProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [containerWidth, setContainerWidth] = useState<number>(() =>
    typeof window !== "undefined" ? Math.min(540, Math.max(280, window.innerWidth - 32)) : 520
  );
  const [numPages, setNumPages] = useState<number>(1);
  const [pageNumber, setPageNumber] = useState<number>(target.page);
  const [pageSizePt, setPageSizePt] = useState<{ w: number; h: number }>({ w: 595, h: 842 });
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [loadingPdf, setLoadingPdf] = useState<boolean>(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState<number>(0);

  // Measure available width so PDF fits cleanly on 360px modals and desktop sidebars
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const updateWidth = () => {
      const next = Math.floor(el.clientWidth - 24);
      if (next > 0) setContainerWidth(Math.min(540, Math.max(260, next)));
    };
    updateWidth();
    const ro = new ResizeObserver(updateWidth);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Sync target page whenever a different citation or document is opened
  useEffect(() => {
    setPageNumber(target.page);
  }, [target.document_id, target.page, target.snippet]);

  // Fetch the authenticated PDF as a Blob so 401/403/404 are handled explicitly
  useEffect(() => {
    const controller = new AbortController();
    let activeObjectUrl: string | null = null;

    setLoadingPdf(true);
    setLoadError(null);
    setBlobUrl(null);

    fetch(`/api/documents/${target.document_id}/file`, {
      cache: "no-store",
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
    })
      .then(async (res) => {
        if (res.status === 401) {
          throw new Error("Session expired or unauthorized (401). Please sign in again.");
        }
        if (res.status === 404) {
          throw new Error("Document not found or access denied (404).");
        }
        if (!res.ok) {
          const body = await res.json().catch(() => ({}));
          throw new Error(body.detail ?? `Server returned HTTP ${res.status}`);
        }
        return res.blob();
      })
      .then((blob) => {
        if (controller.signal.aborted) return;
        activeObjectUrl = URL.createObjectURL(blob);
        setBlobUrl(activeObjectUrl);
        setLoadingPdf(false);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setLoadingPdf(false);
        setLoadError(err instanceof Error ? err.message : "Failed to fetch PDF");
      });

    return () => {
      controller.abort();
      if (activeObjectUrl) {
        URL.revokeObjectURL(activeObjectUrl);
      }
    };
  }, [target.document_id, token, attempt]);

  const renderWidth = containerWidth;
  const scale = renderWidth / (pageSizePt.w || 595);
  const activeRects = useMemo(() => {
    const match = target.bboxes.find((b) => b.page === pageNumber);
    return match ? match.rects : [];
  }, [target.bboxes, pageNumber]);

  return (
    <aside
      aria-label="PDF Document Viewer"
      className="pdf-pane fixed inset-0 z-50 md:static md:z-auto w-full md:w-[340px] lg:w-[440px] xl:w-[540px] shrink-0 h-full bg-white dark:bg-slate-900 md:border-l border-slate-200 dark:border-slate-800 flex flex-col overflow-hidden"
    >
      <div className="pdf-header flex items-center justify-between gap-2 px-3 py-2.5 border-b border-slate-200 dark:border-slate-800 shrink-0">
        <div className="min-w-0">
          <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100 truncate m-0">
            {target.title}
          </h3>
          <span className="muted text-xs">
            Page {pageNumber} of {numPages}
          </span>
        </div>
        <button
          type="button"
          className="btn-secondary min-w-[44px] min-h-[44px] md:min-h-[36px] shrink-0"
          onClick={onClose}
        >
          Close
        </button>
      </div>

      <div className="pdf-toolbar flex flex-wrap items-center gap-2 px-3 py-2 border-b border-slate-200 dark:border-slate-800 shrink-0">
        <button
          type="button"
          className="btn-secondary min-w-[44px] min-h-[44px] md:min-h-[34px]"
          disabled={pageNumber <= 1}
          onClick={() => setPageNumber((p) => Math.max(1, p - 1))}
        >
          Prev
        </button>
        <button
          type="button"
          className="btn-secondary min-w-[44px] min-h-[44px] md:min-h-[34px]"
          disabled={pageNumber >= numPages}
          onClick={() => setPageNumber((p) => Math.min(numPages, p + 1))}
        >
          Next
        </button>
        <span className="ml-auto text-xs font-semibold px-2.5 py-1 rounded-full bg-amber-100 text-amber-950 dark:bg-amber-900/60 dark:text-amber-200">
          {activeRects.length > 0
            ? `${activeRects.length} highlighted region(s)`
            : "No highlight on this page"}
        </span>
      </div>

      <div
        ref={wrapRef}
        className="pdf-canvas-wrap flex-1 min-h-0 overflow-auto p-3 bg-slate-200 dark:bg-slate-950 flex justify-center items-start"
      >
        {loadingPdf && (
          <div className="pdf-state-box card my-auto text-center max-w-sm w-full flex flex-col items-center gap-3">
            <div className="spinner" aria-label="Loading PDF" />
            <p className="muted">Loading PDF...</p>
          </div>
        )}

        {!loadingPdf && loadError && (
          <div className="pdf-state-box card my-auto text-center max-w-sm w-full flex flex-col items-center gap-3">
            <p className="error" role="alert">Could not load PDF: {loadError}</p>
            <button
              type="button"
              className="btn-primary"
              onClick={() => setAttempt((a) => a + 1)}
            >
              Retry
            </button>
          </div>
        )}

        {!loadingPdf && !loadError && blobUrl && (
          <PdfDocument
            file={blobUrl}
            onLoadSuccess={({ numPages: total }) => setNumPages(total)}
            onLoadError={(err) => setLoadError(err.message)}
            loading={
              <div className="pdf-state-box card my-auto text-center max-w-sm w-full flex flex-col items-center gap-3">
                <div className="spinner" aria-label="Rendering PDF" />
                <p className="muted">Rendering PDF page...</p>
              </div>
            }
          >
            <div
              className="pdf-page-box relative bg-white shadow-md"
              style={{ width: renderWidth }}
            >
              <Page
                pageNumber={pageNumber}
                width={renderWidth}
                renderAnnotationLayer={false}
                onLoadSuccess={(page) =>
                  setPageSizePt({ w: page.originalWidth, h: page.originalHeight })
                }
              />
              {activeRects.map(([x0, y0, x1, y1], idx) => (
                <div
                  key={idx}
                  className="pdf-highlight"
                  title={target.snippet}
                  style={{
                    left: `${x0 * scale}px`,
                    top: `${y0 * scale}px`,
                    width: `${Math.max(4, (x1 - x0) * scale)}px`,
                    height: `${Math.max(4, (y1 - y0) * scale)}px`,
                  }}
                />
              ))}
            </div>
          </PdfDocument>
        )}
      </div>
    </aside>
  );
}
