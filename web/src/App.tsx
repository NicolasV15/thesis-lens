import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchAiAccess,
  fetchAnalytics,
  fetchCitations,
  fetchEvolution,
  fetchFigures,
  fetchGraph,
  fetchOverview,
  fetchReviews,
  fetchTables,
  postUiContext,
} from "./api";
import { AiAccessModal } from "./components/AiAccessModal";
import { AnalyticsView } from "./components/AnalyticsView";
import { CitationEvolutionView } from "./components/CitationEvolutionView";
import { FigureView } from "./components/FigureView";
import { GraphView } from "./components/GraphView";
import { OverviewView } from "./components/OverviewView";
import { ReviewsDrawer } from "./components/ReviewsDrawer";
import { TableView } from "./components/TableView";
import type {
  AiAccessResponse,
  AnalyticsResponse,
  CitationsResponse,
  EvolutionResponse,
  FiguresResponse,
  GraphResponse,
  NavigateCommand,
  OverviewResponse,
  ReviewsResponse,
  TablesResponse,
} from "./types";

type ActiveView = "overview" | "figures" | "tables" | "analytics" | "citations" | "graph";
type ThemeMode = "dark" | "light";

function getInitialTheme(): ThemeMode {
  try {
    const saved = window.localStorage.getItem("thesis-lens-theme");
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Ignore storage access restrictions
  }
  return "dark";
}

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
  const [reviews, setReviews] = useState<ReviewsResponse | null>(null);
  const [reviewsOpen, setReviewsOpen] = useState(false);
  const [highlightReviewId, setHighlightReviewId] = useState<string | null>(null);
  const [navDirective, setNavDirective] = useState<NavigateCommand | null>(null);
  const [aiAccessOpen, setAiAccessOpen] = useState(false);
  const [aiAccessData, setAiAccessData] = useState<AiAccessResponse | null>(null);
  const [aiAccessLoading, setAiAccessLoading] = useState(false);
  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sseState, setSseState] = useState<"connecting" | "live" | "offline">("connecting");

  // Track interactive state for POST /api/ui-context
  const uiStateRef = useRef<{
    compare_figures: string[];
    selected_figure: string | null;
    search_query: string;
    selected_table: string | null;
  }>({
    compare_figures: [],
    selected_figure: null,
    search_query: "",
    selected_table: null,
  });
  const [uiPing, setUiPing] = useState(0);

  const loadCore = useCallback(async (forceRefresh = false) => {
    try {
      const [ov, figs, tabs, revs] = await Promise.all([
        fetchOverview(forceRefresh),
        fetchFigures(),
        fetchTables(),
        fetchReviews(),
      ]);
      setOverview(ov);
      setFigures(figs);
      setTables(tabs);
      setReviews(revs);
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

  const applyNavigate = useCallback((cmd: NavigateCommand) => {
    const stamped = { ...cmd, _seq: Date.now() };
    if (cmd.view) {
      setView(cmd.view);
    } else if (cmd.compare_figures?.length || cmd.figure) {
      setView("figures");
    } else if (cmd.table || cmd.search_query) {
      setView("tables");
    } else if (cmd.analytics_scope) {
      setView("analytics");
    }
    if (cmd.analytics_scope) {
      setAnalyticsScope(cmd.analytics_scope);
    }
    if (typeof cmd.open_reviews === "boolean") {
      setReviewsOpen(cmd.open_reviews);
    }
    if (cmd.review_id) {
      setHighlightReviewId(cmd.review_id);
      setReviewsOpen(true);
    }
    setNavDirective(stamped);
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.setAttribute("content", theme);
    try {
      window.localStorage.setItem("thesis-lens-theme", theme);
    } catch {
      // Ignore storage access restrictions
    }
  }, [theme]);

  const openAiAccess = useCallback(() => {
    setAiAccessOpen(true);
    setAiAccessLoading(true);
    fetchAiAccess()
      .then(setAiAccessData)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)))
      .finally(() => setAiAccessLoading(false));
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
    es.addEventListener("overlay_updated", () => {
      setSseState("live");
      void loadCore(false);
    });
    es.addEventListener("navigate", (ev) => {
      setSseState("live");
      try {
        const parsed = JSON.parse((ev as MessageEvent).data) as NavigateCommand;
        applyNavigate(parsed);
      } catch {
        // Ignore malformed navigate payloads
      }
    });
    es.onerror = () => setSseState("offline");
    return () => es.close();
  }, [loadCore, applyNavigate]);

  // Debounced UI context reporting to POST /api/ui-context
  useEffect(() => {
    const timer = window.setTimeout(() => {
      void postUiContext({
        view,
        analytics_scope: analyticsScope,
        reviews_open: reviewsOpen,
        ...uiStateRef.current,
      });
    }, 220);
    return () => window.clearTimeout(timer);
  }, [view, analyticsScope, reviewsOpen, uiPing]);

  const handleFigureUiState = useCallback(
    (st: { compare_figures: string[]; selected_figure: string | null }) => {
      uiStateRef.current.compare_figures = st.compare_figures;
      uiStateRef.current.selected_figure = st.selected_figure;
      setUiPing((n) => n + 1);
    },
    [],
  );

  const handleTableUiState = useCallback(
    (st: { search_query: string; selected_table: string | null }) => {
      uiStateRef.current.search_query = st.search_query;
      uiStateRef.current.selected_table = st.selected_table;
      setUiPing((n) => n + 1);
    },
    [],
  );

  const s = overview?.summary;
  const openReviewCount = reviews?.summary.open ?? overview?.review_summary?.open ?? 0;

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
          <button
            type="button"
            className={`btn-secondary small reviews-trigger ${openReviewCount > 0 ? "has-open" : ""}`}
            onClick={() => setReviewsOpen(true)}
          >
            审阅
            {openReviewCount > 0 && <span className="badge badge-warn">{openReviewCount}</span>}
          </button>
          <button
            type="button"
            className="btn-secondary small ai-access-trigger"
            onClick={openAiAccess}
          >
            AI Access
            <span className="badge badge-readonly mono">12</span>
          </button>
          <button
            type="button"
            className="btn-secondary small"
            aria-label={theme === "dark" ? "Switch to Light theme" : "Switch to Dark theme"}
            onClick={() => setTheme((prev) => (prev === "dark" ? "light" : "dark"))}
          >
            {theme === "dark" ? "Light" : "Dark"}
          </button>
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
            {view === "figures" && figures && (
              <FigureView
                data={figures}
                navDirective={navDirective}
                onUiStateChange={handleFigureUiState}
              />
            )}
            {view === "tables" && tables && (
              <TableView
                data={tables}
                navDirective={navDirective}
                onUiStateChange={handleTableUiState}
              />
            )}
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

      <ReviewsDrawer
        open={reviewsOpen}
        data={reviews}
        highlightReviewId={highlightReviewId}
        onClose={() => {
          setReviewsOpen(false);
          setHighlightReviewId(null);
        }}
        onJump={applyNavigate}
        onRefresh={() => void loadCore(false)}
      />

      <AiAccessModal
        open={aiAccessOpen}
        data={aiAccessData}
        loading={aiAccessLoading}
        onClose={() => setAiAccessOpen(false)}
      />
    </div>
  );
}
