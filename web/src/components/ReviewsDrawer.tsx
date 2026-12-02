import { useEffect, useMemo, useRef, useState } from "react";
import { updateReviewStatus } from "../api";
import type {
  NavigateCommand,
  ReviewCategory,
  ReviewItem,
  ReviewSeverity,
  ReviewStatus,
  ReviewsResponse,
} from "../types";

interface ReviewsDrawerProps {
  open: boolean;
  data: ReviewsResponse | null;
  highlightReviewId?: string | null;
  onClose: () => void;
  onJump: (cmd: NavigateCommand) => void;
  onRefresh: () => void;
}

const SEVERITY_META: Record<ReviewSeverity, { label: string; cls: string }> = {
  error: { label: "错误", cls: "badge-err" },
  warn: { label: "警示", cls: "badge-warn" },
  suggestion: { label: "建议", cls: "badge-readonly" },
};

const CATEGORY_LABELS: Record<ReviewCategory, string> = {
  visual: "图面",
  consistency: "一致性",
  prose: "行文",
  structure: "结构",
  blind_review: "盲审",
};

const STATUS_LABELS: Record<ReviewStatus, string> = {
  open: "待处理",
  resolved: "已解决",
  dismissed: "已忽略",
};

export function ReviewsDrawer({
  open,
  data,
  highlightReviewId,
  onClose,
  onJump,
  onRefresh,
}: ReviewsDrawerProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [statusFilter, setStatusFilter] = useState<"open" | "all" | "resolved" | "dismissed">("open");
  const [severityFilter, setSeverityFilter] = useState<"all" | ReviewSeverity>("all");
  const [categoryFilter, setCategoryFilter] = useState<"all" | ReviewCategory>("all");
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (open && !dlg.open) {
      dlg.showModal();
    } else if (!open && dlg.open) {
      dlg.close();
    }
  }, [open]);

  // Progressive fallback for <dialog closedby="any">
  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg || "closedBy" in HTMLDialogElement.prototype) return;
    let pressedOutside = false;
    const isOutside = (e: globalThis.PointerEvent) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    const onDown = (e: globalThis.PointerEvent) => {
      pressedOutside = isOutside(e);
    };
    const onUp = (e: globalThis.PointerEvent) => {
      if (pressedOutside && isOutside(e) && dlg.open) {
        dlg.close();
      }
    };
    dlg.addEventListener("pointerdown", onDown);
    dlg.addEventListener("pointerup", onUp);
    return () => {
      dlg.removeEventListener("pointerdown", onDown);
      dlg.removeEventListener("pointerup", onUp);
    };
  }, []);

  const reviews = data?.reviews ?? [];
  const filtered = useMemo(() => {
    return reviews.filter((r) => {
      if (statusFilter !== "all" && r.status !== statusFilter) return false;
      if (severityFilter !== "all" && r.severity !== severityFilter) return false;
      if (categoryFilter !== "all" && r.category !== categoryFilter) return false;
      return true;
    });
  }, [reviews, statusFilter, severityFilter, categoryFilter]);

  const handleStatusChange = async (id: string, status: ReviewStatus) => {
    setBusyId(id);
    try {
      await updateReviewStatus(id, status);
      onRefresh();
    } finally {
      setBusyId(null);
    }
  };

  const handleLocate = (r: ReviewItem) => {
    onClose();
    if (r.target_type === "figure") {
      onJump({ view: "figures", figure: r.target_id });
    } else if (r.target_type === "table") {
      onJump({ view: "tables", table: r.target_id });
    } else if (r.target_type === "citation") {
      onJump({ view: "citations" });
    } else if (r.target_type === "chapter") {
      onJump({ view: "analytics", analytics_scope: r.target_id });
    } else {
      onJump({ view: "overview" });
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className="reviews-drawer"
      aria-labelledby="reviews-drawer-title"
      {...({ closedby: "any" } as Record<string, string>)}
      onClose={onClose}
    >
      <div className="reviews-drawer-inner">
        <header className="detail-header">
          <div>
            <h1 id="reviews-drawer-title">审阅意见 ({data?.summary.open ?? 0} 待处理)</h1>
            <div className="mono muted small">
              共 {data?.summary.total ?? 0} · 已解决 {data?.summary.resolved ?? 0} · 已忽略 {data?.summary.dismissed ?? 0}
            </div>
          </div>
          <button
            type="button"
            className="btn-ghost"
            aria-label="关闭审阅抽屉"
            onClick={() => dialogRef.current?.close()}
          >
            ✕
          </button>
        </header>

        <div className="drawer-filters">
          <div className="segmented" role="group" aria-label="状态筛选">
            {(["open", "all", "resolved", "dismissed"] as const).map((st) => (
              <button
                key={st}
                type="button"
                aria-pressed={statusFilter === st}
                onClick={() => setStatusFilter(st)}
              >
                {st === "all" ? "全部" : STATUS_LABELS[st]}
              </button>
            ))}
          </div>

          <select
            aria-label="按级别筛选"
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value as typeof severityFilter)}
          >
            <option value="all">全部级别</option>
            <option value="error">错误</option>
            <option value="warn">警示</option>
            <option value="suggestion">建议</option>
          </select>

          <select
            aria-label="按类别筛选"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value as typeof categoryFilter)}
          >
            <option value="all">全部类别</option>
            {(Object.keys(CATEGORY_LABELS) as ReviewCategory[]).map((cat) => (
              <option key={cat} value={cat}>
                {CATEGORY_LABELS[cat]}
              </option>
            ))}
          </select>
        </div>

        <div className="drawer-body">
          {filtered.length === 0 ? (
            <div className="empty-inline">当前筛选下无审阅意见</div>
          ) : (
            <ul className="todo-list">
              {filtered.map((r) => {
                const sev = SEVERITY_META[r.severity] ?? SEVERITY_META.warn;
                const isHl = highlightReviewId === r.id;
                return (
                  <li key={r.id} className={`review-card ${isHl ? "is-selected" : ""}`}>
                    <div className="todo-head">
                      <div className="todo-head-main">
                        <span className={`badge ${sev.cls}`}>{sev.label}</span>
                        <span className="badge badge-neutral">{CATEGORY_LABELS[r.category] ?? r.category}</span>
                        <span className="mono small muted">
                          {r.target_type}:{r.target_id}
                        </span>
                      </div>
                      <span className="mono small muted">{r.id}</span>
                    </div>

                    <div className="review-summary">{r.summary}</div>
                    {r.detail && <div className="small">{r.detail}</div>}
                    {r.evidence_quote && (
                      <blockquote className="review-quote">{r.evidence_quote}</blockquote>
                    )}

                    <div className="review-actions">
                      <button
                        type="button"
                        className="btn-secondary small"
                        onClick={() => handleLocate(r)}
                      >
                        定位
                      </button>
                      {r.status !== "resolved" && (
                        <button
                          type="button"
                          className="btn-secondary small"
                          disabled={busyId === r.id}
                          onClick={() => void handleStatusChange(r.id, "resolved")}
                        >
                          已解决
                        </button>
                      )}
                      {r.status !== "dismissed" && (
                        <button
                          type="button"
                          className="btn-ghost small"
                          disabled={busyId === r.id}
                          onClick={() => void handleStatusChange(r.id, "dismissed")}
                        >
                          忽略
                        </button>
                      )}
                      {r.status !== "open" && (
                        <button
                          type="button"
                          className="btn-ghost small"
                          disabled={busyId === r.id}
                          onClick={() => void handleStatusChange(r.id, "open")}
                        >
                          重开
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </dialog>
  );
}
