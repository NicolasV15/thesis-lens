import { useMemo, useState } from "react";
import { copyToClipboard } from "../api";
import type { GraphNode, GraphResponse, LabelKind } from "../types";

interface GraphViewProps {
  data: GraphResponse;
}

type KindFilter = "all" | "figure" | "table" | "equation" | "sec";

const KIND_META: Record<LabelKind, { label: string; color: string; bg: string }> = {
  figure: { label: "图", color: "var(--accent)", bg: "var(--accent-soft)" },
  table: { label: "表", color: "var(--ok)", bg: "var(--ok-bg)" },
  equation: { label: "公式", color: "var(--indigo)", bg: "var(--indigo-bg)" },
  chapter: { label: "章", color: "var(--ok)", bg: "var(--ok-bg)" },
  section: { label: "节", color: "var(--warn)", bg: "var(--warn-bg)" },
  other: { label: "其他", color: "var(--text-muted)", bg: "var(--surface-subtle)" },
};

function visualCharWidth(str: string): number {
  let w = 0;
  for (const ch of str) {
    w += ch.charCodeAt(0) > 127 ? 1.85 : 1;
  }
  return w;
}

function matchesKind(kind: LabelKind, filter: KindFilter): boolean {
  if (filter === "all") return true;
  if (filter === "sec") return kind === "chapter" || kind === "section";
  return kind === filter;
}

export function GraphView({ data }: GraphViewProps) {
  const [kindFilter, setKindFilter] = useState<KindFilter>("all");
  const [chapterFilter, setChapterFilter] = useState("all");
  const [crossOnly, setCrossOnly] = useState(false);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<
    { type: "chapter"; id: string } | { type: "node"; label: string } | null
  >(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const s = data.summary;

  const filteredNodes = useMemo(() => {
    const q = search.trim().toLowerCase();
    return data.nodes.filter((n) => {
      if (!matchesKind(n.kind, kindFilter)) return false;
      if (chapterFilter !== "all" && n.chapter_id !== chapterFilter) return false;
      if (crossOnly && n.cross_incoming_count === 0) return false;
      if (q) {
        const hay = `${n.label} ${n.title} ${n.number} ${n.file}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [data.nodes, kindFilter, chapterFilter, crossOnly, search]);

  // Compute filtered chapter-to-chapter directed edges
  const activeChapterEdges = useMemo(() => {
    return data.chapter_edges
      .map((edge) => {
        if (crossOnly && !edge.is_cross_chapter) return null;
        let cnt = 0;
        if (kindFilter === "all") {
          cnt = edge.count;
        } else if (kindFilter === "sec") {
          cnt = (edge.by_kind.chapter ?? 0) + (edge.by_kind.section ?? 0);
        } else {
          cnt = edge.by_kind[kindFilter] ?? 0;
        }
        if (cnt <= 0) return null;
        return { ...edge, filteredCount: cnt };
      })
      .filter((e): e is NonNullable<typeof e> => e !== null);
  }, [data.chapter_edges, kindFilter, crossOnly]);

  // Layout chapter hubs in a clean circle inside SVG
  const svgW = 820;
  const svgH = 360;
  const cx = svgW / 2;
  const cy = svgH / 2;
  const rx = 278;
  const ry = 122;

  const chapterPositions = useMemo(() => {
    const chs = data.chapters;
    const map = new Map<string, { x: number; y: number; ch: (typeof chs)[number] }>();
    const n = chs.length;
    chs.forEach((ch, idx) => {
      if (n === 1) {
        map.set(ch.id, { x: cx, y: cy, ch });
      } else {
        const angle = -Math.PI / 2 + (idx / n) * Math.PI * 2;
        map.set(ch.id, {
          x: cx + Math.cos(angle) * rx,
          y: cy + Math.sin(angle) * ry,
          ch,
        });
      }
    });
    return map;
  }, [data.chapters]);

  const maxEdgeWeight = Math.max(
    1,
    ...activeChapterEdges.filter((e) => e.is_cross_chapter).map((e) => e.filteredCount),
  );

  const selectedNode: GraphNode | null = useMemo(() => {
    if (selected?.type !== "node") return null;
    return data.nodes.find((n) => n.label === selected.label) ?? null;
  }, [selected, data.nodes]);

  const selectedChapter = useMemo(() => {
    if (selected?.type !== "chapter") return null;
    return data.chapters.find((c) => c.id === selected.id) ?? null;
  }, [selected, data.chapters]);

  const selectedChapterOutgoing = useMemo(() => {
    if (!selectedChapter) return [];
    const raw = data.outgoing_by_chapter[selectedChapter.id] ?? [];
    return raw.filter((r) => matchesKind(r.target_kind, kindFilter) && (!crossOnly || r.is_cross_chapter));
  }, [selectedChapter, data.outgoing_by_chapter, kindFilter, crossOnly]);

  const selectedChapterIncoming = useMemo(() => {
    if (!selectedChapter) return [];
    const out: { label: string; kind: LabelKind; title: string; ref: GraphNode["incoming_refs"][number] }[] = [];
    for (const n of data.nodes) {
      if (n.chapter_id !== selectedChapter.id || !matchesKind(n.kind, kindFilter)) continue;
      for (const r of n.incoming_refs) {
        if (crossOnly && !r.is_cross_chapter) continue;
        out.push({ label: n.label, kind: n.kind, title: n.title, ref: r });
      }
    }
    return out;
  }, [selectedChapter, data.nodes, kindFilter, crossOnly]);

  const filteredOrphans = useMemo(
    () =>
      data.orphan_labels.filter(
        (o) =>
          matchesKind(o.kind, kindFilter) &&
          (chapterFilter === "all" || o.chapter_id === chapterFilter),
      ),
    [data.orphan_labels, kindFilter, chapterFilter],
  );

  const handleCopy = async (key: string, val: string) => {
    await copyToClipboard(val);
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 1300);
  };

  return (
    <div className="view-stack">
      <section className="metric-grid" aria-label="Cross-reference graph metrics">
        <div className="metric-card">
          <div className="metric-label">已定义标签</div>
          <div className="metric-value">{s.total_labels}</div>
          <div className="metric-sub">
            图 {s.by_kind.figure} · 表 {s.by_kind.table} · 式 {s.by_kind.equation}
          </div>
        </div>
        <div className="metric-card">
          <div className="metric-label">总引用次数</div>
          <div className="metric-value">{s.total_refs}</div>
          <div className="metric-sub">有效解析 {s.resolved_refs}</div>
        </div>
        <div className="metric-card">
          <div className="metric-label">跨章引用</div>
          <div className="metric-value">{s.cross_chapter_refs}</div>
          <div className="metric-sub">跨章节依赖边</div>
        </div>
        <div className="metric-card">
          <div className="metric-label">同章引用</div>
          <div className="metric-value">{s.same_chapter_refs}</div>
          <div className="metric-sub">章内局部引用</div>
        </div>
        <div className={`metric-card ${s.orphan_label_count > 0 ? "metric-card-warn" : ""}`}>
          <div className="metric-label">孤儿标签</div>
          <div className="metric-value">{s.orphan_label_count}</div>
          <div className="metric-sub">零入度 \label</div>
        </div>
        <div className={`metric-card ${s.dangling_ref_count > 0 ? "metric-card-warn" : ""}`}>
          <div className="metric-label">悬空引用</div>
          <div className="metric-value">{s.dangling_ref_count}</div>
          <div className="metric-sub">未匹配目标 \ref</div>
        </div>
      </section>

      <section className="toolbar" aria-label="Graph filters">
        <div className="segmented" role="group" aria-label="目标类型筛选">
          {(
            [
              ["all", "全部"],
              ["figure", `图 (${s.by_kind.figure})`],
              ["table", `表 (${s.by_kind.table})`],
              ["equation", `公式 (${s.by_kind.equation})`],
              ["sec", `章节 (${s.by_kind.chapter + s.by_kind.section})`],
            ] as const
          ).map(([val, lbl]) => (
            <button
              key={val}
              type="button"
              aria-pressed={kindFilter === val}
              onClick={() => setKindFilter(val)}
            >
              {lbl}
            </button>
          ))}
        </div>

        <select
          aria-label="按章节筛选标签"
          value={chapterFilter}
          onChange={(e) => setChapterFilter(e.target.value)}
        >
          <option value="all">全部章节 ({data.chapters.length})</option>
          {data.chapters.map((ch) => (
            <option key={ch.id} value={ch.id}>
              {ch.number !== null ? `第${ch.number}章 ` : ""}
              {ch.title}
            </option>
          ))}
        </select>

        <label className="checkbox-pill">
          <input
            type="checkbox"
            checked={crossOnly}
            onChange={(e) => setCrossOnly(e.target.checked)}
          />
          仅跨章引用
        </label>

        <input
          type="search"
          aria-label="过滤标签或标题"
          placeholder="搜索 \label / 标题"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="search-input"
        />
      </section>

      <div className="analytics-split">
        <div className="view-stack">
          <section className="panel" aria-label="Chapter cross-reference flow graph">
            <div className="panel-header">
              <h2>章节交叉引用流向图</h2>
              <span className="small muted">点击章节节点查看出/入引用明细</span>
            </div>
            {data.chapters.length === 0 ? (
              <div className="empty-inline">无章节交叉引用数据</div>
            ) : (
              <div className="graph-svg-wrap">
                <svg
                  viewBox={`0 0 ${svgW} ${svgH}`}
                  className="graph-svg"
                  role="img"
                  aria-label="Chapter cross-reference directed graph"
                >
                  <defs>
                    <marker
                      id="ref-arrow"
                      viewBox="0 0 10 10"
                      refX="8"
                      refY="5"
                      markerWidth="6"
                      markerHeight="6"
                      orient="auto-start-reverse"
                    >
                      <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)" />
                    </marker>
                  </defs>

                  {activeChapterEdges
                    .filter((e) => e.is_cross_chapter)
                    .map((edge) => {
                      const p1 = chapterPositions.get(edge.source);
                      const p2 = chapterPositions.get(edge.target);
                      if (!p1 || !p2) return null;
                      const dx = p2.x - p1.x;
                      const dy = p2.y - p1.y;
                      const dist = Math.hypot(dx, dy) || 1;
                      const pad = 48;
                      const sx = p1.x + (dx / dist) * pad;
                      const sy = p1.y + (dy / dist) * pad;
                      const ex = p2.x - (dx / dist) * pad;
                      const ey = p2.y - (dy / dist) * pad;
                      const nx = -dy / dist;
                      const ny = dx / dist;
                      const curve = 26;
                      const mx = (sx + ex) / 2 + nx * curve;
                      const my = (sy + ey) / 2 + ny * curve;
                      const strokeW = 1.4 + (edge.filteredCount / maxEdgeWeight) * 3.2;
                      const highlighted =
                        selected?.type === "chapter" &&
                        (selected.id === edge.source || selected.id === edge.target);

                      return (
                        <g key={`${edge.source}->${edge.target}`}>
                          <path
                            d={`M ${sx.toFixed(1)} ${sy.toFixed(1)} Q ${mx.toFixed(1)} ${my.toFixed(1)} ${ex.toFixed(1)} ${ey.toFixed(1)}`}
                            fill="none"
                            stroke={highlighted ? "var(--accent)" : "var(--border-strong)"}
                            strokeWidth={strokeW}
                            strokeOpacity={selected?.type === "chapter" && !highlighted ? 0.25 : 0.9}
                            markerEnd="url(#ref-arrow)"
                          />
                          <circle
                            cx={mx}
                            cy={my}
                            r="11"
                            fill="var(--surface)"
                            stroke={highlighted ? "var(--accent)" : "var(--border-strong)"}
                            strokeWidth="1"
                          />
                          <text
                            x={mx}
                            y={my + 3.5}
                            textAnchor="middle"
                            fontSize="10"
                            fontFamily="var(--mono)"
                            fill="var(--accent)"
                          >
                            {edge.filteredCount}
                          </text>
                        </g>
                      );
                    })}

                  {data.chapters.map((ch) => {
                    const pos = chapterPositions.get(ch.id);
                    if (!pos) return null;
                    const isSel = selected?.type === "chapter" && selected.id === ch.id;
                    const rawTitle = ch.display_title || ch.title;
                    const shortName =
                      ch.number !== null
                        ? `第${ch.number}章`
                        : rawTitle.length > 14
                          ? `${rawTitle.slice(0, 13)}…`
                          : rawTitle;
                    const statsText = `${ch.label_count}L · ↑${ch.cross_outgoing} ↓${ch.cross_incoming}`;
                    const labelUnits = Math.max(visualCharWidth(shortName), visualCharWidth(statsText) * 0.85);
                    const boxW = Math.max(106, Math.min(188, Math.ceil(labelUnits * 7.8 + 28)));
                    return (
                      <g
                        key={ch.id}
                        className="graph-hub"
                        role="button"
                        tabIndex={0}
                        aria-label={`${shortName}：${ch.label_count} 标签，跨章出 ${ch.cross_outgoing}，跨章入 ${ch.cross_incoming}`}
                        onClick={() => setSelected({ type: "chapter", id: ch.id })}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            setSelected({ type: "chapter", id: ch.id });
                          }
                        }}
                      >
                        <title>{rawTitle}</title>
                        <rect
                          x={pos.x - boxW / 2}
                          y={pos.y - 25}
                          width={boxW}
                          height={50}
                          rx={10}
                          fill={isSel ? "var(--accent)" : "var(--surface-subtle)"}
                          stroke={isSel ? "var(--accent)" : "var(--border-strong)"}
                          strokeWidth={isSel ? 2 : 1.2}
                        />
                        <text
                          x={pos.x}
                          y={pos.y - 3}
                          textAnchor="middle"
                          fontSize="12"
                          fontWeight="600"
                          fill={isSel ? "var(--on-accent)" : "var(--text)"}
                        >
                          {shortName}
                        </text>
                        <text
                          x={pos.x}
                          y={pos.y + 14}
                          textAnchor="middle"
                          fontSize="10"
                          fontFamily="var(--mono)"
                          fill={isSel ? "var(--on-accent)" : "var(--text-muted)"}
                        >
                          {statsText}
                        </text>
                      </g>
                    );
                  })}
                </svg>
              </div>
            )}
          </section>

          <section className="panel" aria-label="Label nodes directory">
            <div className="panel-header">
              <h2 id="graph-nodes-title">标签节点清单 ({filteredNodes.length})</h2>
            </div>
            {filteredNodes.length === 0 ? (
              <div className="empty-inline">无匹配标签节点</div>
            ) : (
              <div tabIndex={0} role="region" aria-labelledby="graph-nodes-title" className="table-scroll table-scroll-compact">
                <table className="data-table">
                  <caption className="sr-only">论文已定义标签与引用入度清单</caption>
                  <thead>
                    <tr>
                      <th scope="col">类型</th>
                      <th scope="col">标签</th>
                      <th scope="col">标题 / 位置</th>
                      <th scope="col" className="num">入度 (跨章)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredNodes.map((n) => {
                      const km = KIND_META[n.kind];
                      const active = selected?.type === "node" && selected.label === n.label;
                      return (
                        <tr
                          key={n.label}
                          className={active ? "row-selected" : undefined}
                        >
                          <td>
                            <span
                              className="badge"
                              style={{ background: km.bg, color: km.color }}
                            >
                              {km.label}
                            </span>
                          </td>
                          <th scope="row" className="mono">
                            <button
                              type="button"
                              className="btn-link mono"
                              onClick={() => setSelected({ type: "node", label: n.label })}
                            >
                              {n.label}
                            </button>
                          </th>
                          <td className="small">
                            <div className="truncate" style={{ maxWidth: 280 }} title={n.title}>
                              {n.title}
                            </div>
                            <div className="mono muted small">
                              {n.file}:{n.line}
                            </div>
                          </td>
                          <td className="num mono">
                            {n.is_orphan ? (
                              <span className="badge badge-warn">0</span>
                            ) : (
                              <>
                                {n.incoming_count}
                                {n.cross_incoming_count > 0 && (
                                  <span className="muted"> ({n.cross_incoming_count})</span>
                                )}
                              </>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>

        <aside className="panel kwic-drawer" aria-label="Node reference inspector">
          <div className="panel-header">
            <h2>节点引用检视</h2>
            {selected && (
              <button
                type="button"
                className="btn-ghost small"
                onClick={() => setSelected(null)}
              >
                清除
              </button>
            )}
          </div>

          {!selected ? (
            <div className="empty-inline">选择左侧章节或标签查看引用上下文</div>
          ) : selectedNode ? (
            <div className="kwic-body">
              <div className="todo-head">
                <span
                  className="badge"
                  style={{
                    background: KIND_META[selectedNode.kind].bg,
                    color: KIND_META[selectedNode.kind].color,
                  }}
                >
                  {KIND_META[selectedNode.kind].label}
                </span>
                <strong className="mono">{selectedNode.label}</strong>
                <button
                  type="button"
                  className="btn-secondary small mono"
                  onClick={() => void handleCopy(selectedNode.label, `\\ref{${selectedNode.label}}`)}
                >
                  {copiedKey === selectedNode.label ? "已复制" : "复制 \\ref"}
                </button>
              </div>
              <div className="small">{selectedNode.title}</div>
              <div className="mono small muted">
                定义于 {selectedNode.file}:{selectedNode.line} · {selectedNode.section_title}
              </div>

              <h3 className="subhead">入向引用 ({selectedNode.incoming_count})</h3>
              {selectedNode.incoming_refs.length === 0 ? (
                <div className="muted small">零入向引用（孤儿标签）</div>
              ) : (
                <ul className="hit-list kwic-hits">
                  {selectedNode.incoming_refs.map((r, i) => (
                    <li key={`${r.file}-${r.line}-${i}`} className="hit-item">
                      <div className="todo-head">
                        <span className="mono small muted">
                          {r.file}:{r.line} · \{r.cmd}
                        </span>
                        {r.is_cross_chapter && <span className="badge badge-readonly">跨章</span>}
                      </div>
                      <div className="hit-text">{r.snippet}</div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : selectedChapter ? (
            <div className="kwic-body">
              <div>
                <strong>
                  {selectedChapter.number !== null ? `第${selectedChapter.number}章 ` : ""}
                  {selectedChapter.title}
                </strong>
                <div className="mono small muted">
                  {selectedChapter.file} · 标签 {selectedChapter.label_count} · 出 {selectedChapter.outgoing_refs} · 入 {selectedChapter.incoming_refs}
                </div>
              </div>

              <h3 className="subhead">出向引用 ({selectedChapterOutgoing.length})</h3>
              {selectedChapterOutgoing.length === 0 ? (
                <div className="muted small">无匹配出向引用</div>
              ) : (
                <ul className="hit-list compact-scroll-list">
                  {selectedChapterOutgoing.slice(0, 40).map((r, i) => (
                    <li key={`out-${r.file}-${r.line}-${r.target}-${i}`} className="hit-item">
                      <div className="todo-head">
                        <button
                          type="button"
                          className="btn-link mono small"
                          onClick={() => setSelected({ type: "node", label: r.target })}
                        >
                          → {r.target}
                        </button>
                        {r.is_cross_chapter && <span className="badge badge-readonly">跨章</span>}
                      </div>
                      <div className="mono small muted">
                        {r.file}:{r.line}
                      </div>
                      <div className="small muted">{r.snippet}</div>
                    </li>
                  ))}
                </ul>
              )}

              <h3 className="subhead">入向引用 ({selectedChapterIncoming.length})</h3>
              {selectedChapterIncoming.length === 0 ? (
                <div className="muted small">无匹配入向引用</div>
              ) : (
                <ul className="hit-list compact-scroll-list">
                  {selectedChapterIncoming.slice(0, 40).map((item, i) => (
                    <li key={`in-${item.label}-${item.ref.file}-${item.ref.line}-${i}`} className="hit-item">
                      <div className="todo-head">
                        <button
                          type="button"
                          className="btn-link mono small"
                          onClick={() => setSelected({ type: "node", label: item.label })}
                        >
                          ← {item.label}
                        </button>
                        {item.ref.is_cross_chapter && <span className="badge badge-readonly">跨章</span>}
                      </div>
                      <div className="mono small muted">
                        来自 {item.ref.file}:{item.ref.line}
                      </div>
                      <div className="small muted">{item.ref.snippet}</div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : null}
        </aside>
      </div>

      <div className="two-col-grid">
        <section className="panel" aria-label="Orphan labels">
          <div className="panel-header">
            <h2 id="orphan-labels-title">孤儿标签（已定义但零 \ref）</h2>
            <span className={`badge ${filteredOrphans.length > 0 ? "badge-warn" : "badge-ok"}`}>
              {filteredOrphans.length}
            </span>
          </div>
          {filteredOrphans.length === 0 ? (
            <div className="empty-inline">无孤儿标签</div>
          ) : (
            <div tabIndex={0} role="region" aria-labelledby="orphan-labels-title" className="table-scroll table-scroll-compact">
              <table className="data-table">
                <caption className="sr-only">未被引用的孤儿标签列表</caption>
                <thead>
                  <tr>
                    <th scope="col">类型</th>
                    <th scope="col">标签</th>
                    <th scope="col">位置</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredOrphans.map((o) => {
                    const km = KIND_META[o.kind];
                    return (
                      <tr key={o.label}>
                        <td>
                          <span className="badge" style={{ background: km.bg, color: km.color }}>
                            {km.label}
                          </span>
                        </td>
                        <th scope="row" className="mono">
                          <button
                            type="button"
                            className="btn-link mono"
                            onClick={() => setSelected({ type: "node", label: o.label })}
                          >
                            {o.label}
                          </button>
                        </th>
                        <td className="mono small muted">
                          {o.file}:{o.line}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="panel" aria-label="Dangling references">
          <div className="panel-header">
            <h2 id="dangling-refs-title">悬空引用（\ref 目标未定义）</h2>
            <span className={`badge ${data.dangling_refs.length > 0 ? "badge-err" : "badge-ok"}`}>
              {data.dangling_refs.length}
            </span>
          </div>
          {data.dangling_refs.length === 0 ? (
            <div className="empty-inline">全部 \ref 均匹配到有效 \label</div>
          ) : (
            <div tabIndex={0} role="region" aria-labelledby="dangling-refs-title" className="table-scroll table-scroll-compact">
              <table className="data-table">
                <caption className="sr-only">无匹配目标标签的悬空引用</caption>
                <thead>
                  <tr>
                    <th scope="col">目标键</th>
                    <th scope="col" className="num">次数</th>
                    <th scope="col">引用位置</th>
                  </tr>
                </thead>
                <tbody>
                  {data.dangling_refs.map((d) => (
                    <tr key={d.label}>
                      <th scope="row" className="mono">
                        <span className="badge badge-err mono">{d.label}</span>
                      </th>
                      <td className="num mono">{d.count}</td>
                      <td className="mono small muted">
                        {d.locations.map((l) => `${l.file}:${l.line}`).join(", ")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
