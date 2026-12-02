import { useEffect, useState } from "react";
import { copyToClipboard, fetchChecks } from "../api";
import type { ExternalCheckResult, OverviewResponse } from "../types";
import { MathText } from "./MathText";

interface OverviewViewProps {
  data: OverviewResponse;
  onNavigate: (view: "overview" | "figures" | "tables") => void;
}

function formatNum(n: number): string {
  return n.toLocaleString("en-US");
}

function budgetState(chars: number, min: number | null, max: number | null): "ok" | "under" | "over" {
  if (min !== null && chars < min) return "under";
  if (max !== null && chars > max) return "over";
  return "ok";
}

const ROLE_LABELS: Record<string, string> = {
  body: "正文",
  frontmatter: "前置",
  backmatter: "后置",
};

export function OverviewView({ data, onNavigate }: OverviewViewProps) {
  const [checks, setChecks] = useState<ExternalCheckResult[]>([]);
  const [checksLoading, setChecksLoading] = useState(false);
  const [checksError, setChecksError] = useState<string | null>(null);
  const [expandedCheck, setExpandedCheck] = useState<Record<string, boolean>>({});
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [chapterRoleFilter, setChapterRoleFilter] = useState<"body" | "all">("body");

  const loadChecks = async (refresh = false) => {
    if (data.external_checks_configured === 0) return;
    setChecksLoading(true);
    setChecksError(null);
    try {
      const res = await fetchChecks(refresh);
      setChecks(res.checks);
    } catch (err) {
      setChecksError(err instanceof Error ? err.message : String(err));
    } finally {
      setChecksLoading(false);
    }
  };

  useEffect(() => {
    void loadChecks(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.revision, data.external_checks_configured]);

  const s = data.summary;
  const visibleAllChapters = data.chapters.filter((c) => c.role !== "hidden");
  const bodyChapters = visibleAllChapters.filter((c) => (c.role ?? (c.is_numbered ? "body" : "frontmatter")) === "body");
  const displayedChapters =
    chapterRoleFilter === "body" && bodyChapters.length > 0 ? bodyChapters : visibleAllChapters;
  const maxChapterChars = Math.max(
    1,
    ...displayedChapters.map((c) => Math.max(c.char_count, c.budget?.max_chars ?? 0)),
  );

  const handleCopy = async (id: string, value: string) => {
    await copyToClipboard(value);
    setCopiedId(id);
    window.setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1500);
  };

  return (
    <div className="view-stack">
      <section className="metric-grid" aria-label="Core metrics">
        <div className="metric-card">
          <div className="metric-label">正文字符</div>
          <div className="metric-value">{formatNum(s.total_chars)}</div>
          <div className="metric-sub">
            {s.chapter_count} 章 · {s.section_count} 节
          </div>
        </div>
        <button type="button" className="metric-card metric-card-btn" onClick={() => onNavigate("figures")}>
          <div className="metric-label">插图</div>
          <div className="metric-value">{s.figure_count}</div>
          <div className="metric-sub">
            {s.figure_asset_count} 资源 · {s.orphan_figure_count} 孤儿 · {s.stale_figure_count} 滞后
          </div>
        </button>
        <button type="button" className="metric-card metric-card-btn" onClick={() => onNavigate("tables")}>
          <div className="metric-label">表格</div>
          <div className="metric-value">{s.table_count}</div>
          <div className="metric-sub">
            {s.complex_table_count > 0 ? `${s.complex_table_count} 含复杂宏` : "全部结构化解析"}
          </div>
        </button>
        <div className="metric-card">
          <div className="metric-label">编号公式</div>
          <div className="metric-value">{s.equation_count}</div>
          <div className="metric-sub">{s.tex_file_count} 活跃 .tex</div>
        </div>
        <div className="metric-card">
          <div className="metric-label">参考文献</div>
          <div className="metric-value">{s.bib_entry_count}</div>
          <div className="metric-sub">
            已引 {s.cited_bib_count} · 未引 {s.uncited_bib_count}
            {s.missing_cite_count > 0 ? ` · 缺键 ${s.missing_cite_count}` : ""}
          </div>
        </div>
        <div className={`metric-card ${s.todo_count > 0 ? "metric-card-warn" : ""}`}>
          <div className="metric-label">待补槽位</div>
          <div className="metric-value">{s.todo_count}</div>
          <div className="metric-sub">{data.project.todo_macros.map((m) => `\\${m}`).join(" ")}</div>
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2 id="chapter-stats-caption">章节体量、预算与密度</h2>
          <div className="compare-controls">
            {bodyChapters.length > 0 && bodyChapters.length < visibleAllChapters.length && (
              <div className="segmented" role="group" aria-label="文档范围">
                <button
                  type="button"
                  aria-pressed={chapterRoleFilter === "body"}
                  onClick={() => setChapterRoleFilter("body")}
                >
                  正文 ({bodyChapters.length})
                </button>
                <button
                  type="button"
                  aria-pressed={chapterRoleFilter === "all"}
                  onClick={() => setChapterRoleFilter("all")}
                >
                  全部 ({visibleAllChapters.length})
                </button>
              </div>
            )}
            <span className="badge badge-neutral">{displayedChapters.length} 文档</span>
          </div>
        </div>
        <div tabIndex={0} role="region" aria-labelledby="chapter-stats-caption" className="table-scroll">
          <table className="data-table">
            <caption className="sr-only">章节体量、预算与密度统计</caption>
            <thead>
              <tr>
                <th scope="col">章节</th>
                <th scope="col" className="num">字符数</th>
                <th scope="col" className="budget-col">预算进度</th>
                <th scope="col" className="num">图</th>
                <th scope="col" className="num">表</th>
                <th scope="col" className="num">引文</th>
                <th scope="col" className="num">密度 (/万字)</th>
              </tr>
            </thead>
            <tbody>
              {displayedChapters.map((ch) => {
                const state = ch.budget
                  ? budgetState(ch.char_count, ch.budget.min_chars, ch.budget.max_chars)
                  : "ok";
                const fillPct = Math.min(100, (ch.char_count / maxChapterChars) * 100);
                const minPct = ch.budget?.min_chars
                  ? Math.min(100, (ch.budget.min_chars / maxChapterChars) * 100)
                  : null;
                const maxPct = ch.budget?.max_chars
                  ? Math.min(100, (ch.budget.max_chars / maxChapterChars) * 100)
                  : null;
                const titleText = ch.display_title || ch.title;

                return (
                  <tr key={`${ch.file}-${ch.id}`}>
                    <th scope="row" className="chapter-cell">
                      <span className="chapter-title">
                        {ch.number !== null ? `第${ch.number}章 ` : ""}
                        {titleText}
                        {chapterRoleFilter === "all" && ch.role && ch.role !== "body" && (
                          <span className="badge badge-neutral" style={{ marginLeft: 6 }}>
                            {ROLE_LABELS[ch.role] ?? ch.role}
                          </span>
                        )}
                      </span>
                      <span className="mono muted small">{ch.file}</span>
                    </th>
                    <td className="num mono">{formatNum(ch.char_count)}</td>
                    <td className="budget-col">
                      {ch.budget ? (
                        <>
                          <div className="budget-track" title={`${ch.budget.min_chars ?? 0}–${ch.budget.max_chars ?? "∞"}`}>
                            {minPct !== null && maxPct !== null && (
                              <div
                                className="budget-band"
                                style={{ left: `${minPct}%`, width: `${Math.max(1, maxPct - minPct)}%` }}
                              />
                            )}
                            <div className={`budget-fill budget-${state}`} style={{ width: `${fillPct}%` }} />
                          </div>
                          <div className="budget-meta mono">
                            {formatNum(ch.budget.min_chars ?? 0)}–{ch.budget.max_chars ? formatNum(ch.budget.max_chars) : "∞"}
                          </div>
                        </>
                      ) : (
                        <span className="muted small">—</span>
                      )}
                    </td>
                    <td className="num mono">{ch.figure_count}</td>
                    <td className="num mono">{ch.table_count}</td>
                    <td className="num mono">{ch.cite_count}</td>
                    <td className="num mono muted">
                      {ch.figure_density_per_10k}图 / {ch.table_density_per_10k}表 / {ch.cite_density_per_10k}引
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <div className="two-col-grid">
        <section className="panel">
          <div className="panel-header">
            <h2>待补槽位清单</h2>
            <span className={`badge ${data.todos.length > 0 ? "badge-warn" : "badge-ok"}`}>
              {data.todos.length}
            </span>
          </div>
          {data.todos.length === 0 ? (
            <div className="empty-inline">无待补宏</div>
          ) : (
            <ul className="todo-list">
              {data.todos.map((item) => {
                const loc = `${item.file}:${item.line}`;
                return (
                  <li key={item.id} className="todo-item">
                    <div className="todo-head">
                      <div className="todo-head-main">
                        {item.priority && (
                          <span className={`badge mono ${item.priority === "P0" ? "badge-err" : "badge-warn"}`}>
                            {item.priority}
                          </span>
                        )}
                        <span className="badge badge-warn mono">\{item.macro}</span>
                        <span className="todo-section">
                          {item.override_title
                            ? item.override_title
                            : `${item.chapter_num !== null ? `第${item.chapter_num}章 · ` : ""}${item.section_title}`}
                        </span>
                      </div>
                      <button
                        type="button"
                        className="btn-ghost mono small todo-loc-btn"
                        title={loc}
                        onClick={() => void handleCopy(item.id, loc)}
                      >
                        {copiedId === item.id ? "已复制" : loc}
                      </button>
                    </div>
                    <div className="todo-text">
                      {item.text_segments?.length ? (
                        <MathText segments={item.text_segments} />
                      ) : (
                        item.text
                      )}
                    </div>
                    <div className="todo-context">
                      {item.context_segments?.length ? (
                        <MathText segments={item.context_segments} />
                      ) : (
                        item.context
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="panel">
          <div className="panel-header">
            <h2>外部只读审计</h2>
            {data.external_checks_configured > 0 && (
              <button
                type="button"
                className="btn-secondary"
                disabled={checksLoading}
                onClick={() => void loadChecks(true)}
              >
                {checksLoading ? "运行中…" : "重新运行"}
              </button>
            )}
          </div>
          {data.external_checks_configured === 0 ? (
            <div className="empty-inline">未配置 external_checks</div>
          ) : checksError ? (
            <div className="error-box">{checksError}</div>
          ) : checksLoading && checks.length === 0 ? (
            <div className="empty-inline">正在执行只读审计…</div>
          ) : (
            <div className="check-list">
              {checks.map((chk) => {
                const open = !!expandedCheck[chk.name];
                return (
                  <div key={chk.name} className="check-card">
                    <div className="check-row">
                      <span className={`badge badge-${chk.status === "pass" ? "ok" : chk.status === "warn" ? "warn" : "err"}`}>
                        {chk.status.toUpperCase()}
                      </span>
                      <strong className="check-name">{chk.name}</strong>
                      <span className="mono muted small">{chk.duration_ms} ms</span>
                      <button
                        type="button"
                        className="btn-ghost small"
                        onClick={() => setExpandedCheck((prev) => ({ ...prev, [chk.name]: !prev[chk.name] }))}
                      >
                        {open ? "收起" : "详情"}
                      </button>
                    </div>
                    <div className="check-summary">{chk.summary}</div>
                    {open && (
                      <pre className="code-pre">
                        {chk.stdout || chk.stderr || "(no output)"}
                      </pre>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
