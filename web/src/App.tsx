import { useCallback, useEffect, useState } from "react";
import { fetchFigures, fetchOverview, fetchTables } from "./api";
import { FigureView } from "./components/FigureView";
import { OverviewView } from "./components/OverviewView";
import { TableView } from "./components/TableView";
import type { FiguresResponse, OverviewResponse, TablesResponse } from "./types";

type ActiveView = "overview" | "figures" | "tables";

export function App() {
  const [view, setView] = useState<ActiveView>("overview");
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [figures, setFigures] = useState<FiguresResponse | null>(null);
  const [tables, setTables] = useState<TablesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sseState, setSseState] = useState<"connecting" | "live" | "offline">("connecting");

  const loadAll = useCallback(async (forceRefresh = false) => {
    try {
      const [ov, figs, tabs] = await Promise.all([
        fetchOverview(forceRefresh),
        fetchFigures(),
        fetchTables(),
      ]);
      setOverview(ov);
      setFigures(figs);
      setTables(tabs);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll(false);
  }, [loadAll]);

  useEffect(() => {
    const es = new EventSource("/api/events");
    es.addEventListener("ready", () => setSseState("live"));
    es.addEventListener("reload", () => {
      setSseState("live");
      void loadAll(false);
    });
    es.onerror = () => setSseState("offline");
    return () => es.close();
  }, [loadAll]);

  const s = overview?.summary;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">thesis-lens</span>
          <span className="project-name">{overview?.project.name ?? "Loading…"}</span>
          <span className="badge badge-readonly">READ-ONLY</span>
        </div>

        <nav className="main-nav" aria-label="主视图切换">
          <button
            type="button"
            aria-current={view === "overview" ? "page" : undefined}
            onClick={() => setView("overview")}
          >
            总览
          </button>
          <button
            type="button"
            aria-current={view === "figures" ? "page" : undefined}
            onClick={() => setView("figures")}
          >
            图库与对比 {s ? `(${s.figure_count})` : ""}
          </button>
          <button
            type="button"
            aria-current={view === "tables" ? "page" : undefined}
            onClick={() => setView("tables")}
          >
            表格与数值 {s ? `(${s.table_count})` : ""}
          </button>
        </nav>

        <div className="topbar-right">
          <span className={`sse-dot sse-${sseState}`} title={`SSE: ${sseState}`}>
            {sseState === "live" ? "实时监听" : sseState === "connecting" ? "连接中" : "已断开"}
          </span>
          <button type="button" className="btn-secondary small" onClick={() => void loadAll(true)}>
            刷新
          </button>
        </div>
      </header>

      <main className="main-content">
        {error && <div className="error-box">{error}</div>}
        {loading && !overview ? (
          <div className="empty-inline">正在解析 LaTeX 工程…</div>
        ) : (
          <>
            {view === "overview" && overview && (
              <OverviewView data={overview} onNavigate={setView} />
            )}
            {view === "figures" && figures && <FigureView data={figures} />}
            {view === "tables" && tables && <TableView data={tables} />}
          </>
        )}
      </main>
    </div>
  );
}
