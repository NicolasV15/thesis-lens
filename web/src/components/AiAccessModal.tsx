import { useEffect, useRef, useState } from "react";
import { copyToClipboard } from "../api";
import type { AiAccessResponse } from "../types";

interface AiAccessModalProps {
  open: boolean;
  data: AiAccessResponse | null;
  loading: boolean;
  onClose: () => void;
}

export function AiAccessModal({ open, data, loading, onClose }: AiAccessModalProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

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

  const handleCopy = async (key: string, text: string) => {
    await copyToClipboard(text);
    setCopiedId(key);
    window.setTimeout(() => setCopiedId((prev) => (prev === key ? null : prev)), 1400);
  };

  const jsonSnippet = data
    ? JSON.stringify(
        {
          mcpServers: {
            "thesis-lens": {
              serverUrl: data.mcp_url,
            },
          },
        },
        null,
        2,
      )
    : "";

  const tomlSnippet = data
    ? `[mcp_servers.thesis_lens]\nurl = "${data.mcp_url}"`
    : "";

  return (
    <dialog
      ref={dialogRef}
      className="ai-access-dialog"
      aria-labelledby="ai-access-title"
      {...({ closedby: "any" } as Record<string, string>)}
      onClose={onClose}
    >
      <div className="ai-access-inner">
        <header className="detail-header">
          <div className="ai-access-head-title">
            <h1 id="ai-access-title">AI Access</h1>
            {data && (
              <span className="badge badge-readonly mono">
                MCP {data.protocol_version} · {data.total_tools} Tools
              </span>
            )}
          </div>
          <button
            type="button"
            className="btn-secondary small"
            onClick={() => dialogRef.current?.close()}
          >
            Close
          </button>
        </header>

        <div className="ai-access-body">
          {loading && !data ? (
            <div className="empty-inline">Loading MCP endpoints…</div>
          ) : data ? (
            <>
              <section className="access-section">
                <div className="access-section-head">
                  <h2>Streamable HTTP Endpoint ({data.protocol_version})</h2>
                  <button
                    type="button"
                    className="btn-secondary small"
                    onClick={() => void handleCopy("url", data.mcp_url)}
                  >
                    {copiedId === "url" ? "Copied" : "Copy URL"}
                  </button>
                </div>
                <pre className="inset-pre">{data.mcp_url}</pre>
              </section>

              <section className="access-section">
                <div className="access-section-head">
                  <h2>Agent Skill (SKILL.md)</h2>
                  <div className="access-btn-row">
                    {data.skill_path && (
                      <button
                        type="button"
                        className="btn-secondary small"
                        onClick={() => void handleCopy("skill-path", data.skill_path!)}
                      >
                        {copiedId === "skill-path" ? "Copied" : "Copy Path"}
                      </button>
                    )}
                    {data.skill_content && (
                      <button
                        type="button"
                        className="btn-secondary small"
                        onClick={() => void handleCopy("skill-md", data.skill_content)}
                      >
                        {copiedId === "skill-md" ? "Copied" : "Copy SKILL.md"}
                      </button>
                    )}
                  </div>
                </div>
                <pre className="inset-pre">{data.skill_path ?? "(SKILL.md not found)"}</pre>
              </section>

              <section className="access-section">
                <div className="access-section-head">
                  <h2>Antigravity / Claude Code (JSON)</h2>
                  <button
                    type="button"
                    className="btn-secondary small"
                    onClick={() => void handleCopy("json", jsonSnippet)}
                  >
                    {copiedId === "json" ? "Copied" : "Copy"}
                  </button>
                </div>
                <pre className="inset-pre">{jsonSnippet}</pre>
              </section>

              <section className="access-section">
                <div className="access-section-head">
                  <h2>Codex CLI (TOML)</h2>
                  <button
                    type="button"
                    className="btn-secondary small"
                    onClick={() => void handleCopy("toml", tomlSnippet)}
                  >
                    {copiedId === "toml" ? "Copied" : "Copy"}
                  </button>
                </div>
                <pre className="inset-pre">{tomlSnippet}</pre>
              </section>

              <section className="access-section">
                <div className="access-section-head">
                  <h2>Stdio CLI Proxy</h2>
                  <button
                    type="button"
                    className="btn-secondary small"
                    onClick={() => void handleCopy("stdio", data.stdio_cmd)}
                  >
                    {copiedId === "stdio" ? "Copied" : "Copy"}
                  </button>
                </div>
                <pre className="inset-pre">{data.stdio_cmd}</pre>
              </section>

              <section className="access-section">
                <div className="access-section-head">
                  <h2>Capabilities Summary ({data.total_tools} Tools)</h2>
                  <span className="mono muted small">
                    {data.connected_browsers} browser SSE connected
                  </span>
                </div>
                <div className="cap-groups">
                  <div className="cap-group">
                    <div className="cap-group-label">
                      Read ({data.tool_groups.read.length})
                    </div>
                    <div className="cap-chips">
                      {data.tool_groups.read.map((t) => (
                        <span key={t.name} className="badge badge-readonly mono" title={t.description}>
                          {t.name}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="cap-group">
                    <div className="cap-group-label">
                      Curate &amp; Review ({data.tool_groups.curate_review.length})
                    </div>
                    <div className="cap-chips">
                      {data.tool_groups.curate_review.map((t) => (
                        <span key={t.name} className="badge badge-indigo mono" title={t.description}>
                          {t.name}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="cap-group">
                    <div className="cap-group-label">
                      Paired UI ({data.tool_groups.paired_ui.length})
                    </div>
                    <div className="cap-chips">
                      {data.tool_groups.paired_ui.map((t) => (
                        <span key={t.name} className="badge badge-ok mono" title={t.description}>
                          {t.name}
                        </span>
                      ))}
                    </div>
                  </div>
                </div>
              </section>
            </>
          ) : null}
        </div>
      </div>
    </dialog>
  );
}
