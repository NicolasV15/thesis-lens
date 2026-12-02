import type { ReactNode } from "react";
import katex from "katex";
import type { TableSegment } from "../types";

interface MathTextProps {
  segments: TableSegment[];
  highlight?: string;
}

function renderHighlightedText(text: string, query: string): ReactNode {
  if (!query.trim()) return text;
  const lower = text.toLowerCase();
  const qLower = query.toLowerCase();
  const parts: ReactNode[] = [];
  let idx = 0;
  let k = 0;
  while (idx < text.length) {
    const found = lower.indexOf(qLower, idx);
    if (found < 0) {
      parts.push(text.slice(idx));
      break;
    }
    if (found > idx) {
      parts.push(text.slice(idx, found));
    }
    parts.push(
      <mark key={k++} className="hl">
        {text.slice(found, found + query.length)}
      </mark>,
    );
    idx = found + query.length;
  }
  return parts;
}

const KATEX_MACROS: Record<string, string> = {
  "\\upmu": "\\mu",
  "\\um": "\\,\\mu\\mathrm{m}",
  "\\degree": "^\\circ",
};

export function MathText({ segments, highlight = "" }: MathTextProps) {
  if (!segments.length) return <span className="muted">—</span>;

  return (
    <span className="math-text">
      {segments.map((seg, i) => {
        if (seg.type === "math") {
          const html = katex.renderToString(seg.value, {
            throwOnError: false,
            displayMode: false,
            strict: false,
            macros: KATEX_MACROS,
          });
          return (
            <span
              key={i}
              className="katex-inline"
              dangerouslySetInnerHTML={{ __html: html }}
            />
          );
        }
        if (seg.type === "todo") {
          return (
            <span key={i} className="cell-todo">
              {renderHighlightedText(seg.value, highlight)}
            </span>
          );
        }
        if (seg.type === "bold") {
          return <strong key={i}>{renderHighlightedText(seg.value, highlight)}</strong>;
        }
        return <span key={i}>{renderHighlightedText(seg.value, highlight)}</span>;
      })}
    </span>
  );
}
