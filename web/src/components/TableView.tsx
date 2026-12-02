import { useEffect, useId, useMemo, useState } from "react";
import { copyToClipboard, searchThesis } from "../api";
import type { NavigateCommand, SearchResponse, TableItem, TablesResponse } from "../types";
import { MathText } from "./MathText";

interface TableViewProps {
  data: TablesResponse;
  navDirective?: NavigateCommand | null;
  onUiStateChange?: (state: { search_query: string; selected_table: string | null }) => void;
}

interface RenderedTableProps {
  table: TableItem;
  highlight?: string;
  showRaw: boolean;
  onToggleRaw: () => void;
  compareSelected: boolean;
  compareDisabled: boolean;
  onToggleCompare: () => void;
  compact?: boolean;
}

function TableCard({
  table,
  highlight = "",
  showRaw,
  onToggleRaw,
  compareSelected,
  compareDisabled,
  onToggleCompare,
  compact = false,
}: RenderedTableProps) {
  const captionId = useId();
  const [copied, setCopied] = useState(false);

  const handleCopyRef = async () => {
    await copyToClipboard(table.label ? `\\ref{${table.label}}` : `${table.file}:${table.line}`);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1200);
  };

  return (
    <article className={`panel table-card ${compareSelected ? "is-selected" : ""}`}>
      <div className="panel-header table-card-header">
        <div className="table-title-block">
          <div className="table-title-row">
            <strong>表 {table.number}</strong>
            <span className="badge badge-neutral">
              {table.row_count}×{table.col_count}
            </span>
            {table.has_complex_macros && (
              <span
                className="badge badge-warn"
                title={`Fallback note: ${table.fallback_reasons.join("; ")}`}
              >
                复杂宏降级
              </span>
            )}
            {(table.open_review_count ?? 0) > 0 && (
              <span className="badge badge-err">审阅 {table.open_review_count}</span>
            )}
            <span className="mono muted small">
              {table.file}:{table.line}
            </span>
          </div>
          <div id={captionId} className="caption-zh">
            {table.caption_zh_segments?.length ? (
              <MathText segments={table.caption_zh_segments} />
            ) : (
              table.caption_zh || table.caption_en || "(无表题)"
            )}
          </div>
          {table.caption_en && table.caption_zh && (
            <div className="caption-en">
              {table.caption_en_segments?.length ? (
                <MathText segments={table.caption_en_segments} />
              ) : (
                table.caption_en
              )}
            </div>
          )}
        </div>

        <div className="table-actions">
          <div className="segmented" role="tablist" aria-label={`表 ${table.number} 视图切换`}>
            <button
              type="button"
              role="tab"
              aria-selected={!showRaw}
              onClick={() => showRaw && onToggleRaw()}
            >
              渲染
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={showRaw}
              onClick={() => !showRaw && onToggleRaw()}
            >
              LaTeX
            </button>
          </div>
          <button type="button" className="btn-ghost small mono" onClick={() => void handleCopyRef()}>
            {copied ? "已复制" : table.label ? "\\ref" : "位置"}
          </button>
          <button
            type="button"
            className={`btn-compare-toggle ${compareSelected ? "is-active" : ""}`}
            disabled={!compareSelected && compareDisabled}
            onClick={onToggleCompare}
          >
            {compareSelected ? "已选对照" : "+ 对照"}
          </button>
        </div>
      </div>

      {showRaw ? (
        <pre className="code-pre">{table.raw_latex}</pre>
      ) : (
        <div
          tabIndex={0}
          role="region"
          aria-labelledby={captionId}
          className={`table-scroll ${compact ? "table-scroll-compact" : ""}`}
        >
          <table className="data-table academic-table">
            <caption className="sr-only">
              表 {table.number} {table.caption_zh || table.caption_en}
            </caption>
            {table.header_rows.length > 0 && (
              <thead>
                {table.header_rows.map((row, rIdx) => (
                  <tr key={`h-${rIdx}`}>
                    {row.map((cell, cIdx) => (
                      <th
                        key={`hc-${rIdx}-${cIdx}`}
                        colSpan={cell.colspan > 1 ? cell.colspan : undefined}
                        rowSpan={cell.rowspan > 1 ? cell.rowspan : undefined}
                        style={{ textAlign: cell.align }}
                      >
                        <MathText segments={cell.segments} highlight={highlight} />
                      </th>
                    ))}
                  </tr>
                ))}
              </thead>
            )}
            <tbody>
              {table.body_rows.map((row, rIdx) => (
                <tr key={`b-${rIdx}`}>
                  {row.map((cell, cIdx) => (
                    <td
                      key={`bc-${rIdx}-${cIdx}`}
                      colSpan={cell.colspan > 1 ? cell.colspan : undefined}
                      rowSpan={cell.rowspan > 1 ? cell.rowspan : undefined}
                      style={{ textAlign: cell.align }}
                    >
                      <MathText segments={cell.segments} highlight={highlight} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {table.refs.length > 0 && (
        <details className="ref-details">
          <summary>正文引用 ({table.refs.length})</summary>
          <ul>
            {table.refs.map((r, i) => (
              <li key={`${r.file}-${r.line}-${i}`}>
                <span className="mono muted small">
                  {r.file}:{r.line}
                </span>{" "}
                {r.snippet}
              </li>
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}

export function TableView({ data, navDirective, onUiStateChange }: TableViewProps) {
  const [chapterFilter, setChapterFilter] = useState("all");
  const [tableFilter, setTableFilter] = useState("");
  const [rawMap, setRawMap] = useState<Record<string, boolean>>({});
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareOpen, setCompareOpen] = useState(false);
  const [compareLayout, setCompareLayout] = useState<"side" | "stack">("side");

  // Global numeric/metric search across tables + prose
  const [globalQuery, setGlobalQuery] = useState("");
  const [searchScope, setSearchScope] = useState<"all" | "tables" | "prose">("all");
  const [searchResult, setSearchResult] = useState<SearchResponse | null>(null);
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    if (!navDirective) return;
    if (navDirective.table) {
      setTableFilter(navDirective.table);
    }
    if (navDirective.search_query) {
      setGlobalQuery(navDirective.search_query);
      void searchThesis(navDirective.search_query, "all").then(setSearchResult);
    }
  }, [navDirective]);

  useEffect(() => {
    onUiStateChange?.({
      search_query: globalQuery,
      selected_table: tableFilter || null,
    });
  }, [globalQuery, tableFilter, onUiStateChange]);

  const filteredTables = useMemo(() => {
    const q = tableFilter.trim().toLowerCase();
    return data.tables.filter((t) => {
      if (chapterFilter !== "all" && t.chapter_id !== chapterFilter) return false;
      if (q) {
        const hay = `${t.number} ${t.label} ${t.caption_zh} ${t.caption_en} ${t.numeric_tokens.join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [data.tables, chapterFilter, tableFilter]);

  const compareTables = useMemo(() => {
    const byId = new Map(data.tables.map((t) => [t.id, t]));
    return compareIds.map((id) => byId.get(id)).filter((t): t is TableItem => !!t);
  }, [compareIds, data.tables]);

  const toggleCompare = (id: string) => {
    setCompareIds((prev) => {
      if (prev.includes(id)) {
        const next = prev.filter((x) => x !== id);
        if (next.length < 2) setCompareOpen(false);
        return next;
      }
      if (prev.length >= 2) return prev;
      return [...prev, id];
    });
  };

  const runGlobalSearch = async (q = globalQuery, scope = searchScope) => {
    const trimmed = q.trim();
    if (!trimmed) {
      setSearchResult(null);
      return;
    }
    setSearching(true);
    try {
      const res = await searchThesis(trimmed, scope);
      setSearchResult(res);
    } finally {
      setSearching(false);
    }
  };

  return (
    <div className="view-stack">
      <section className="panel search-panel" aria-label="Global numeric and metric search">
        <form
          className="global-search-form"
          onSubmit={(e) => {
            e.preventDefault();
            void runGlobalSearch();
          }}
        >
          <input
            type="search"
            aria-label="全书数值与指标检索"
            placeholder="全书数值 / 指标跨表与正文检索（如 92.6、18.4、2.4 kHz）"
            value={globalQuery}
            onChange={(e) => setGlobalQuery(e.target.value)}
            className="search-input search-input-lg"
          />
          <div className="segmented" role="group" aria-label="检索范围">
            {(["all", "tables", "prose"] as const).map((sc) => (
              <button
                key={sc}
                type="button"
                aria-pressed={searchScope === sc}
                onClick={() => {
                  setSearchScope(sc);
                  if (globalQuery.trim()) void runGlobalSearch(globalQuery, sc);
                }}
              >
                {sc === "all" ? "全书" : sc === "tables" ? "仅表格" : "仅正文"}
              </button>
            ))}
          </div>
          <button type="submit" className="btn-primary" disabled={searching}>
            {searching ? "检索中…" : "检索"}
          </button>
          {searchResult && (
            <button
              type="button"
              className="btn-ghost"
              onClick={() => {
                setGlobalQuery("");
                setSearchResult(null);
              }}
            >
              清除
            </button>
          )}
        </form>

        {searchResult && (
          <div className="search-results">
            <div className="search-summary">
              命中 <strong>{searchResult.total_hits}</strong> 处（表格{" "}
              <strong>{searchResult.table_hits.length}</strong> · 正文{" "}
              <strong>{searchResult.prose_hits.length}</strong>）
            </div>
            <div className="two-col-grid">
              {searchResult.scope !== "prose" && (
                <div>
                  <h3 className="subhead">表格单元格命中 ({searchResult.table_hits.length})</h3>
                  {searchResult.table_hits.length === 0 ? (
                    <div className="muted small">无命中</div>
                  ) : (
                    <ul className="hit-list">
                      {searchResult.table_hits.map((h, i) => (
                        <li key={`${h.table_id}-${h.row}-${h.col}-${i}`} className="hit-item">
                          <div className="mono small muted">
                            表 {h.table_number} · R{h.row + 1}C{h.col + 1} · {h.file}:{h.line}
                          </div>
                          <div className="hit-text">{h.cell_text}</div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
              {searchResult.scope !== "tables" && (
                <div>
                  <h3 className="subhead">正文句子命中 ({searchResult.prose_hits.length})</h3>
                  {searchResult.prose_hits.length === 0 ? (
                    <div className="muted small">无命中</div>
                  ) : (
                    <ul className="hit-list">
                      {searchResult.prose_hits.map((h, i) => (
                        <li key={`${h.file}-${h.line}-${i}`} className="hit-item">
                          <div className="mono small muted">
                            {h.chapter_num !== null ? `第${h.chapter_num}章 · ` : ""}
                            {h.file}:{h.line}
                          </div>
                          <div className="hit-text">{h.text}</div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </section>

      <section className="toolbar" aria-label="Table filters">
        <select
          aria-label="按章节筛选表格"
          value={chapterFilter}
          onChange={(e) => setChapterFilter(e.target.value)}
        >
          <option value="all">全部章节 ({data.tables.length})</option>
          {data.chapters.map((ch) => (
            <option key={ch.id} value={ch.id}>
              {ch.number !== null ? `第${ch.number}章 ` : ""}
              {ch.title}
            </option>
          ))}
        </select>

        <input
          type="search"
          aria-label="过滤表号或表题"
          placeholder="过滤表号 / 表题 / 数值"
          value={tableFilter}
          onChange={(e) => setTableFilter(e.target.value)}
          className="search-input"
        />

        <div className="toolbar-spacer" />

        <button
          type="button"
          className="btn-primary"
          disabled={compareTables.length !== 2}
          onClick={() => setCompareOpen((v) => !v)}
        >
          {compareOpen ? "退出双表对照" : `双表对照 (${compareTables.length}/2)`}
        </button>

        {compareOpen && (
          <div className="segmented" role="group" aria-label="双表布局">
            <button
              type="button"
              aria-pressed={compareLayout === "side"}
              onClick={() => setCompareLayout("side")}
            >
              左右
            </button>
            <button
              type="button"
              aria-pressed={compareLayout === "stack"}
              onClick={() => setCompareLayout("stack")}
            >
              上下
            </button>
          </div>
        )}

        {compareIds.length > 0 && (
          <button
            type="button"
            className="btn-ghost"
            onClick={() => {
              setCompareIds([]);
              setCompareOpen(false);
            }}
          >
            清空
          </button>
        )}
      </section>

      {compareOpen && compareTables.length === 2 && (
        <section
          className={`table-compare-grid layout-${compareLayout}`}
          aria-label="Side-by-side table compare"
        >
          {compareTables.map((tab) => (
            <TableCard
              key={`cmp-${tab.id}`}
              table={tab}
              highlight={searchResult?.query ?? ""}
              showRaw={!!rawMap[tab.id]}
              onToggleRaw={() => setRawMap((m) => ({ ...m, [tab.id]: !m[tab.id] }))}
              compareSelected={true}
              compareDisabled={false}
              onToggleCompare={() => toggleCompare(tab.id)}
              compact={true}
            />
          ))}
        </section>
      )}

      <section className="table-stack" aria-label="All tables">
        {filteredTables.map((tab) => (
          <TableCard
            key={tab.id}
            table={tab}
            highlight={searchResult?.query ?? ""}
            showRaw={!!rawMap[tab.id]}
            onToggleRaw={() => setRawMap((m) => ({ ...m, [tab.id]: !m[tab.id] }))}
            compareSelected={compareIds.includes(tab.id)}
            compareDisabled={compareIds.length >= 2}
            onToggleCompare={() => toggleCompare(tab.id)}
          />
        ))}
      </section>
    </div>
  );
}
