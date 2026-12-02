import { useCallback, useEffect, useState } from "react";
import {
  fetchAnalytics,
  fetchCitations,
  fetchEvolution,
  fetchFigures,
  fetchGraph,
  fetchOverview,
  fetchTables,
} from "./api";
import { AnalyticsView } from "./components/AnalyticsView";
import { CitationEvolutionView } from "./components/CitationEvolutionView";
import { FigureView } from "./components/FigureView";
import { GraphView } from "./components/GraphView";
import { OverviewView } from "./components/OverviewView";
import { TableView } from "./components/TableView";
import type {
  AnalyticsResponse,
  CitationsResponse,
  EvolutionResponse,
  FiguresResponse,
  GraphResponse,
  OverviewResponse,
  TablesResponse,
} from "./types";

type ActiveView = "overview" | "figures" | "tables" | "analytics" | "citations" | "graph";

export function App() {
  const [view, setView] = useState<ActiveView>("overview");
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [figures, setFigures] = useState<FiguresResponse | null>(null);
  const [tables, setTables] = useState<TablesResponse | null>(null);
  const [analytics, setAnalytics] = useState<AnalyticsResponse | null>(null);
  const [analyticsScope, setAnalyticsScope] = useState("all");
  const [citations, setCitations] = useState<CitationsResponse | null>(null);
  const [evolution, setEvolution] = useState<EvolutionResponse | null>(null);
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sseState, setSseState] = useState<"connecting" | "live" | "offline">("connecting");

  const loadCore = useCallback(async (forceRefresh = false) => {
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

  const loadAnalytics = useCallback(async (scope: string) => {
    try {
      const res = await fetchAnalytics(scope);
      setAnalytics(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  const loadCitationsAndEvolution = useCallback(async () => {
    try {
      const [cits, evo] = await Promise.all([fetchCitations(), fetchEvolution()]);
      setCitations(cits);
      setEvolution(evo);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  const loadGraph = useCallback(async () => {
    try {
      const res = await fetchGraph();
      setGraph(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void loadCore(false);
  }, [loadCore]);

  useEffect(() => {
    if (view === "analytics") {
      void loadAnalytics(analyticsScope);
    } else if (view === "citations") {
      void loadCitationsAndEvolution();
    } else if (view === "graph") {
      void loadGraph();
    }
  }, [view, analyticsScope, overview?.revision, loadAnalytics, loadCitationsAndEvolution, loadGraph]);

  useEffect(() => {
    const es = new EventSource("/api/events");
    es.addEventListener("ready", () => setSseState("live"));
    es.addEventListener("reload", () => {
      setSseState("live");
      void loadCore(false);
    });
    es.onerror = () => setSseState("offline");
    return () => es.close();
  }, [loadCore]);

  const s = overview?.summary;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">thesis-lens</span>
          <span className="project-name" title={overview?.project.name}>
            {overview?.project.name ?? "Loading…"}
          </span>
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
            图库{s ? ` (${s.figure_count})` : ""}
          </button>
          <button
            type="button"
            aria-current={view === "tables" ? "page" : undefined}
            onClick={() => setView("tables")}
          >
            表格{s ? ` (${s.table_count})` : ""}
          </button>
          <button
            type="button"
            aria-current={view === "analytics" ? "page" : undefined}
            onClick={() => setView("analytics")}
          >
            文本与词云
          </button>
          <button
            type="button"
            aria-current={view === "citations" ? "page" : undefined}
            onClick={() => setView("citations")}
          >
            引文与演化{s ? ` (${s.bib_entry_count})` : ""}
          </button>
          <button
            type="button"
            aria-current={view === "graph" ? "page" : undefined}
            onClick={() => setView("graph")}
          >
            引用图谱
          </button>
        </nav>

        <div className="topbar-right">
          <span className={`sse-dot sse-${sseState}`} title={`SSE: ${sseState}`}>
            {sseState === "live" ? "实时" : sseState === "connecting" ? "连接中" : "断开"}
          </span>
          <button type="button" className="btn-secondary small" onClick={() => void loadCore(true)}>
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
            {view === "analytics" &&
              (analytics ? (
                <AnalyticsView
                  data={analytics}
                  scope={analyticsScope}
                  onScopeChange={setAnalyticsScope}
                />
              ) : (
                <div className="empty-inline">正在计算文本分析与词云…</div>
              ))}
            {view === "citations" &&
              (citations && evolution ? (
                <CitationEvolutionView citations={citations} evolution={evolution} />
              ) : (
                <div className="empty-inline">正在加载引文与 Git 演化数据…</div>
              ))}
            {view === "graph" &&
              (graph ? (
                <GraphView data={graph} />
              ) : (
                <div className="empty-inline">正在构建交叉引用图谱…</div>
              ))}
          </>
        )}
      </main>
    </div>
  );
}
