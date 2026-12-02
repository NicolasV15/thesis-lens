"""Zero-extra-dependency JSON-RPC 2.0 MCP server (Streamable HTTP + stdio) for thesis-lens."""

from __future__ import annotations

import base64
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from . import __version__
from .overlay import (
    VALID_CATEGORIES,
    VALID_FILE_ROLES,
    VALID_SEVERITIES,
    VALID_STATUSES,
    VALID_TARGET_TYPES,
)
from .parser import search_thesis_numbers_and_text

if TYPE_CHECKING:
    from .server import ThesisWorkspace

MCP_PROTOCOL_VERSION = "2025-03-26"

READ_TOOL_NAMES = (
    "thesis_get_overview",
    "thesis_get_chapter",
    "thesis_list_figures",
    "thesis_inspect_figure",
    "thesis_list_tables",
    "thesis_search",
    "thesis_get_diagnostics",
)
CURATE_REVIEW_TOOL_NAMES = (
    "thesis_update_curation",
    "thesis_upsert_reviews",
    "thesis_update_review_status",
)
PAIRED_UI_TOOL_NAMES = (
    "thesis_navigate",
    "thesis_get_ui_context",
)


def locate_skill_file() -> Optional[Path]:
    """Locate bundled skills/thesis-lens/SKILL.md relative to package or working directory."""
    pkg_dir = Path(__file__).resolve().parent
    candidates = [
        pkg_dir.parent.parent / "skills" / "thesis-lens" / "SKILL.md",
        pkg_dir / "skills" / "thesis-lens" / "SKILL.md",
        Path.cwd() / "skills" / "thesis-lens" / "SKILL.md",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return None


def get_grouped_tools() -> Dict[str, List[Dict[str, str]]]:
    by_name = {t["name"]: t["description"] for t in TOOL_DEFINITIONS}
    return {
        "read": [{"name": n, "description": by_name[n]} for n in READ_TOOL_NAMES if n in by_name],
        "curate_review": [
            {"name": n, "description": by_name[n]} for n in CURATE_REVIEW_TOOL_NAMES if n in by_name
        ],
        "paired_ui": [{"name": n, "description": by_name[n]} for n in PAIRED_UI_TOOL_NAMES if n in by_name],
    }

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "thesis_get_overview",
        "description": "Get thesis core metrics, effective curation overlay, chapters with inferred/curated roles and display titles, pending-slot todos, external checks, and review ledger summary.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_checks": {
                    "type": "boolean",
                    "description": "Whether to include declarative read-only external checks output (default false).",
                }
            },
        },
    },
    {
        "name": "thesis_get_chapter",
        "description": "Read cleaned paragraphs, section outline, and counts for a single chapter or document file with pagination.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chapter": {
                    "type": "string",
                    "description": "Chapter id (e.g. 'ch01'), filename (e.g. 'ch01_intro.tex'), or relative path.",
                },
                "offset": {"type": "integer", "minimum": 0, "default": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
            },
            "required": ["chapter"],
        },
    },
    {
        "name": "thesis_list_figures",
        "description": "List thesis figures with physical dimensions, bilingual captions, semantic tags, compare presets, source staleness, and review counts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chapter": {"type": "string", "description": "Optional chapter id filter."},
                "tag": {"type": "string", "description": "Optional semantic figure tag filter."},
                "stale_only": {"type": "boolean", "default": False},
                "multi_only": {"type": "boolean", "default": False},
                "untagged_only": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "thesis_inspect_figure",
        "description": "Inspect one figure in detail: captions, physical dimensions, all in-text \\ref contexts, source script attribution, cached PNG path, and optional inline PNG image block for visual review.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "figure": {
                    "type": "string",
                    "description": "Figure label (e.g. 'fig:array_topology'), id ('fig-1'), number ('1-1'), or filename.",
                },
                "asset_index": {"type": "integer", "minimum": 0, "default": 0},
                "dpi": {"type": "integer", "enum": [180, 300], "default": 180},
                "include_image": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, include an MCP image/png content block so multimodal agents can inspect the rendered figure directly.",
                },
            },
            "required": ["figure"],
        },
    },
    {
        "name": "thesis_list_tables",
        "description": "List parsed LaTeX tables with structured header/body rows, complex-macro fallback notes, and optional raw LaTeX.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chapter": {"type": "string", "description": "Optional chapter id filter."},
                "include_rows": {"type": "boolean", "default": True},
                "include_raw": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "thesis_search",
        "description": "Search normalized numeric values or keywords across both table cells and prose sentences (normalizes \\% and \\, spacing automatically).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query (e.g. '35.15%', '92.6', 'SLR')."},
                "scope": {"type": "string", "enum": ["all", "tables", "prose"], "default": "all"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
            },
            "required": ["query"],
        },
    },
    {
        "name": "thesis_get_diagnostics",
        "description": "Aggregate writing, citation, and cross-reference diagnostics: top word-cloud terms, TF-IDF, n-gram repetitions, long paragraphs, acronym anomalies, uncited/missing citations, orphan labels, and dangling refs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "default": "all", "description": "Analytics scope ('all', 'abstract', or chapter_id)."}
            },
        },
    },
    {
        "name": "thesis_update_curation",
        "description": "Validate and merge curation overrides into external overlay.json (never modifies target LaTeX files) and push SSE overlay_updated.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "patch": {
                    "type": "object",
                    "description": "Partial curation patch with any of: file_roles, display_titles, exclude_files, figure_tags, compare_presets, extra_stopwords, term_aliases, todo_overrides.",
                    "properties": {
                        "file_roles": {
                            "type": "object",
                            "additionalProperties": {"type": "string", "enum": sorted(VALID_FILE_ROLES)},
                        },
                        "display_titles": {"type": "object", "additionalProperties": {"type": "string"}},
                        "exclude_files": {"type": "array", "items": {"type": "string"}},
                        "figure_tags": {
                            "type": "object",
                            "additionalProperties": {"type": "array", "items": {"type": "string"}},
                        },
                        "compare_presets": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "title": {"type": "string"},
                                    "figures": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 4},
                                },
                                "required": ["title", "figures"],
                            },
                        },
                        "extra_stopwords": {"type": "array", "items": {"type": "string"}},
                        "term_aliases": {"type": "object", "additionalProperties": {"type": "string"}},
                        "todo_overrides": {"type": "object"},
                    },
                },
                "replace": {"type": "boolean", "default": False},
            },
            "required": ["patch"],
        },
    },
    {
        "name": "thesis_upsert_reviews",
        "description": "Create or update structured thesis review items in external overlay.json (never edits .tex files) and push SSE overlay_updated.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reviews": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "target_type": {"type": "string", "enum": sorted(VALID_TARGET_TYPES)},
                            "target_id": {"type": "string"},
                            "category": {"type": "string", "enum": sorted(VALID_CATEGORIES)},
                            "severity": {"type": "string", "enum": sorted(VALID_SEVERITIES)},
                            "summary": {"type": "string"},
                            "detail": {"type": "string"},
                            "evidence_quote": {"type": "string"},
                            "status": {"type": "string", "enum": sorted(VALID_STATUSES)},
                            "created_by": {"type": "string"},
                        },
                        "required": ["target_type", "target_id", "category", "severity", "summary"],
                    },
                }
            },
            "required": ["reviews"],
        },
    },
    {
        "name": "thesis_update_review_status",
        "description": "Update a review ledger item's status (open|resolved|dismissed) in external overlay.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "status": {"type": "string", "enum": sorted(VALID_STATUSES)},
            },
            "required": ["id", "status"],
        },
    },
    {
        "name": "thesis_navigate",
        "description": "Send a live navigation command via SSE (/api/events) to switch view, open 2-4 figure compare, inspect a figure/table, trigger search, or open the reviews drawer in connected browsers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "view": {
                    "type": "string",
                    "enum": ["overview", "figures", "tables", "analytics", "citations", "graph"],
                },
                "compare_figures": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of 2-4 figure labels/ids/numbers to open in the side-by-side compare workbench.",
                },
                "figure": {"type": "string", "description": "Optional figure label/id/number to inspect."},
                "table": {"type": "string", "description": "Optional table label/id/number to highlight."},
                "search_query": {"type": "string", "description": "Optional search query to prefill in Tables view."},
                "analytics_scope": {"type": "string", "description": "Optional scope for Analytics view."},
                "open_reviews": {"type": "boolean", "description": "Whether to open the Reviews drawer."},
                "review_id": {"type": "string", "description": "Optional review id to highlight in the Reviews drawer."},
            },
        },
    },
    {
        "name": "thesis_get_ui_context",
        "description": "Read the latest UI view state reported by connected browser clients (active view, selected compare figures, open figure/table, search query).",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _json_text_block(payload: Any) -> Dict[str, Any]:
    return {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}


def _match_figure(figures: List[Dict[str, Any]], query: str) -> Optional[Dict[str, Any]]:
    q = query.strip()
    q_low = q.lower()
    for f in figures:
        if q in (f.get("label"), f.get("id"), f.get("number")) or q in (f.get("labels") or []):
            return f
    for f in figures:
        for asset in f.get("assets") or []:
            if q_low in (
                str(asset.get("filename", "")).lower(),
                str(asset.get("rel_path", "")).lower(),
                Path(str(asset.get("filename", ""))).stem.lower(),
            ):
                return f
    return None


def _match_chapter(chapters: List[Dict[str, Any]], query: str) -> Optional[Dict[str, Any]]:
    q = query.strip()
    q_low = q.lower()
    for ch in chapters:
        if q in (ch.get("id"), ch.get("file"), Path(str(ch.get("file", ""))).name, Path(str(ch.get("file", ""))).stem):
            return ch
        if ch.get("number") is not None and q_low in (str(ch["number"]), f"ch{ch['number']}", f"ch{ch['number']:02d}"):
            return ch
    return None


class ThesisLensMCP:
    """JSON-RPC 2.0 MCP dispatcher bound to a ThesisWorkspace."""

    def __init__(self, workspace: "ThesisWorkspace"):
        self.workspace = workspace

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        args = arguments if isinstance(arguments, dict) else {}
        try:
            content = self._dispatch_tool(name, args)
            return {"content": content, "isError": False}
        except (ValueError, KeyError, FileNotFoundError) as exc:
            return {
                "content": [_json_text_block({"error": str(exc)})],
                "isError": True,
            }
        except Exception as exc:
            return {
                "content": [_json_text_block({"error": f"Tool '{name}' failed: {exc}"})],
                "isError": True,
            }

    def _dispatch_tool(self, name: str, args: Dict[str, Any]) -> List[Dict[str, Any]]:
        ws = self.workspace

        if name == "thesis_get_overview":
            payload = ws.get_overview_payload()
            if args.get("run_checks"):
                payload["external_checks"] = ws.get_checks(refresh=False)
            return [_json_text_block(payload)]

        if name == "thesis_get_chapter":
            ch_query = str(args.get("chapter") or "").strip()
            if not ch_query:
                raise ValueError("chapter parameter is required")
            snap = ws.get_snapshot()
            ov = ws.get_overview_payload()
            ch = _match_chapter(ov["chapters"], ch_query)
            if ch is None:
                raise KeyError(f"Chapter '{ch_query}' not found")
            offset = max(0, int(args.get("offset") or 0))
            limit = max(1, min(100, int(args.get("limit") or 30)))
            paras = [p for p in snap.get("paragraphs", []) if p.get("file") == ch["file"]]
            sliced = paras[offset : offset + limit]
            return [
                _json_text_block(
                    {
                        "chapter": ch,
                        "total_paragraphs": len(paras),
                        "offset": offset,
                        "limit": limit,
                        "paragraphs": [
                            {"line": p["line"], "char_count": p["char_count"], "text": p["text"]}
                            for p in sliced
                        ],
                    }
                )
            ]

        if name == "thesis_list_figures":
            payload = ws.get_figures_payload()
            figs = payload["figures"]
            ch_filter = str(args.get("chapter") or "").strip()
            tag_filter = str(args.get("tag") or "").strip()
            if ch_filter:
                figs = [f for f in figs if f["chapter_id"] == ch_filter or f["file"] == ch_filter]
            if tag_filter:
                figs = [f for f in figs if tag_filter in (f.get("tags") or [])]
            if args.get("stale_only"):
                figs = [f for f in figs if f.get("is_stale")]
            if args.get("multi_only"):
                figs = [f for f in figs if f.get("is_multi_image")]
            if args.get("untagged_only"):
                figs = [f for f in figs if not (f.get("tags") or [])]
            compact = [
                {
                    "id": f["id"],
                    "number": f["number"],
                    "label": f["label"],
                    "chapter_id": f["chapter_id"],
                    "file": f["file"],
                    "line": f["line"],
                    "caption_zh": f["caption_zh"],
                    "caption_en": f["caption_en"],
                    "is_multi_image": f["is_multi_image"],
                    "asset_count": f["asset_count"],
                    "has_source": f["has_source"],
                    "is_stale": f["is_stale"],
                    "ref_count": f["ref_count"],
                    "tags": f.get("tags", []),
                    "open_review_count": f.get("open_review_count", 0),
                    "assets": [
                        {
                            "index": a["index"],
                            "filename": a["filename"],
                            "rel_path": a["rel_path"],
                            "width_mm": a.get("width_mm"),
                            "height_mm": a.get("height_mm"),
                            "aspect_ratio": a.get("aspect_ratio"),
                            "is_stale": a.get("is_stale", False),
                        }
                        for a in f["assets"]
                    ],
                }
                for f in figs
            ]
            return [
                _json_text_block(
                    {
                        "count": len(compact),
                        "orphan_figure_count": len(payload["orphan_figures"]),
                        "compare_presets": payload.get("compare_presets", []),
                        "figures": compact,
                    }
                )
            ]

        if name == "thesis_inspect_figure":
            q = str(args.get("figure") or "").strip()
            if not q:
                raise ValueError("figure parameter is required")
            payload = ws.get_figures_payload()
            fig = _match_figure(payload["figures"], q)
            if fig is None:
                raise KeyError(f"Figure '{q}' not found")
            asset_idx = max(0, int(args.get("asset_index") or 0))
            dpi = 300 if int(args.get("dpi") or 180) >= 240 else 180
            include_image = bool(args.get("include_image", False))

            rendered_path: Optional[Path] = None
            rendered_mime: Optional[str] = None
            if asset_idx < len(fig["assets"]):
                asset = fig["assets"][asset_idx]
                p = Path(asset["path"]) if asset.get("path") else None
                if p and p.is_file():
                    rendered_path, rendered_mime = ws.asset_manager.render_asset(p, dpi=dpi)

            reviews = [
                r
                for r in ws.overlay.get_reviews()
                if r.get("target_type") == "figure"
                and r.get("target_id") in {fig["id"], fig["label"], fig["number"], *fig.get("labels", [])}
            ]
            detail = {
                "id": fig["id"],
                "number": fig["number"],
                "label": fig["label"],
                "labels": fig["labels"],
                "chapter_id": fig["chapter_id"],
                "chapter_title": fig["chapter_title"],
                "section_title": fig["section_title"],
                "file": fig["file"],
                "line": fig["line"],
                "caption_zh": fig["caption_zh"],
                "caption_en": fig["caption_en"],
                "tags": fig.get("tags", []),
                "assets": fig["assets"],
                "refs": fig["refs"],
                "rendered_image_path": str(rendered_path) if rendered_path else None,
                "rendered_dpi": dpi,
                "reviews": reviews,
            }
            blocks: List[Dict[str, Any]] = [_json_text_block(detail)]
            if include_image and rendered_path and rendered_path.is_file() and rendered_mime:
                raw_bytes = rendered_path.read_bytes()
                blocks.append(
                    {
                        "type": "image",
                        "data": base64.b64encode(raw_bytes).decode("ascii"),
                        "mimeType": rendered_mime,
                    }
                )
            return blocks

        if name == "thesis_list_tables":
            payload = ws.get_tables_payload()
            tabs = payload["tables"]
            ch_filter = str(args.get("chapter") or "").strip()
            if ch_filter:
                tabs = [t for t in tabs if t["chapter_id"] == ch_filter or t["file"] == ch_filter]
            include_rows = bool(args.get("include_rows", True))
            include_raw = bool(args.get("include_raw", False))
            out = []
            for t in tabs:
                entry: Dict[str, Any] = {
                    "id": t["id"],
                    "number": t["number"],
                    "label": t["label"],
                    "chapter_id": t["chapter_id"],
                    "file": t["file"],
                    "line": t["line"],
                    "caption_zh": t["caption_zh"],
                    "caption_en": t["caption_en"],
                    "row_count": t["row_count"],
                    "col_count": t["col_count"],
                    "has_complex_macros": t["has_complex_macros"],
                    "fallback_reasons": t["fallback_reasons"],
                    "ref_count": t["ref_count"],
                    "open_review_count": t.get("open_review_count", 0),
                }
                if include_rows:
                    entry["headers"] = [[c["plain"] for c in r] for r in t["header_rows"]]
                    entry["rows"] = [[c["plain"] for c in r] for r in t["body_rows"]]
                if include_raw:
                    entry["raw_latex"] = t["raw_latex"]
                out.append(entry)
            return [_json_text_block({"count": len(out), "tables": out})]

        if name == "thesis_search":
            q = str(args.get("query") or "").strip()
            if not q:
                raise ValueError("query parameter is required")
            scope = str(args.get("scope") or "all")
            if scope not in ("all", "tables", "prose"):
                scope = "all"
            limit = max(1, min(200, int(args.get("limit") or 50)))
            res = search_thesis_numbers_and_text(ws.get_snapshot(), q, scope=scope, limit=limit)
            return [_json_text_block(res)]

        if name == "thesis_get_diagnostics":
            scope = str(args.get("scope") or "all")
            an = ws.get_analytics(scope=scope)
            cits = ws.get_citations()
            gr = ws.get_graph()
            diag = {
                "scope": scope,
                "word_cloud_top_zh": an["word_cloud"]["zh_terms"][:25],
                "word_cloud_top_en": an["word_cloud"]["en_terms"][:25],
                "chapter_tfidf": an["chapter_tfidf"],
                "ngram_repetitions": an["ngram_repetitions"][:15],
                "paragraph_summary": {k: v for k, v in an["paragraphs"].items() if k != "long_paragraphs"},
                "long_paragraphs": an["paragraphs"]["long_paragraphs"][:10],
                "acronym_issues": [a for a in an["acronyms"] if a["status"] != "ok"][:30],
                "citation_summary": cits["summary"],
                "uncited_entries": cits["uncited_entries"][:20],
                "missing_citations": cits["missing_citations"][:20],
                "graph_summary": gr["summary"],
                "orphan_labels": gr["orphan_labels"][:30],
                "dangling_refs": gr["dangling_refs"][:20],
            }
            return [_json_text_block(diag)]

        if name == "thesis_update_curation":
            patch = args.get("patch")
            replace = bool(args.get("replace", False))
            updated = ws.update_curation(patch, replace=replace)
            return [
                _json_text_block(
                    {
                        "ok": True,
                        "updated_at": updated["updated_at"],
                        "curation": updated["curation"],
                    }
                )
            ]

        if name == "thesis_upsert_reviews":
            reviews = args.get("reviews")
            updated, upserted = ws.upsert_reviews(reviews)
            return [
                _json_text_block(
                    {
                        "ok": True,
                        "upserted_count": len(upserted),
                        "upserted": upserted,
                        "total_reviews": len(updated["reviews"]),
                    }
                )
            ]

        if name == "thesis_update_review_status":
            rid = str(args.get("id") or "").strip()
            status = str(args.get("status") or "").strip()
            if not rid:
                raise ValueError("id parameter is required")
            updated_item = ws.update_review_status(rid, status)
            return [_json_text_block({"ok": True, "review": updated_item})]

        if name == "thesis_navigate":
            nav_payload: Dict[str, Any] = {}
            for key in (
                "view",
                "compare_figures",
                "figure",
                "table",
                "search_query",
                "analytics_scope",
                "open_reviews",
                "review_id",
            ):
                if key in args and args[key] is not None:
                    nav_payload[key] = args[key]
            subscribers = ws.dispatch_navigate(nav_payload)
            return [
                _json_text_block(
                    {
                        "dispatched": True,
                        "connected_browsers": subscribers,
                        "payload": nav_payload,
                    }
                )
            ]

        if name == "thesis_get_ui_context":
            return [_json_text_block(ws.get_ui_context())]

        raise KeyError(f"Unknown MCP tool: {name}")

    def handle_jsonrpc(self, message: Any) -> Tuple[Optional[Dict[str, Any]], int]:
        """Handle a single JSON-RPC 2.0 request/notification. Returns (response_dict_or_None, http_status)."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return (
                {
                    "jsonrpc": "2.0",
                    "id": message.get("id") if isinstance(message, dict) else None,
                    "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 request"},
                },
                400,
            )

        method = message.get("method")
        req_id = message.get("id")
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        is_notification = "id" not in message

        if method == "notifications/initialized" or (is_notification and str(method).startswith("notifications/")):
            return None, 202

        if method == "initialize":
            client_proto = str(params.get("protocolVersion") or MCP_PROTOCOL_VERSION)
            return (
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": client_proto,
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "thesis-lens", "version": __version__},
                    },
                },
                200,
            )

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}, 200

        if method == "tools/list":
            return (
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"tools": TOOL_DEFINITIONS},
                },
                200,
            )

        if method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments")
            if not isinstance(tool_name, str) or not tool_name:
                return (
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": "tools/call requires a string 'name'"},
                    },
                    200,
                )
            known = {t["name"] for t in TOOL_DEFINITIONS}
            if tool_name not in known:
                return (
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
                    },
                    200,
                )
            result = self.call_tool(tool_name, tool_args if isinstance(tool_args, dict) else {})
            return {"jsonrpc": "2.0", "id": req_id, "result": result}, 200

        if is_notification:
            return None, 202

        return (
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            },
            200,
        )


def run_stdio_server(
    workspace: Optional["ThesisWorkspace"] = None,
    server_url: Optional[str] = None,
    stdin=None,
    stdout=None,
) -> int:
    """Run newline-delimited JSON-RPC 2.0 MCP over stdio (direct workspace or HTTP proxy)."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    mcp = ThesisLensMCP(workspace) if workspace is not None else None
    endpoint = f"{server_url.rstrip('/')}/mcp" if server_url else None

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
            out_stream.write(json.dumps(err, ensure_ascii=False) + "\n")
            out_stream.flush()
            continue

        if endpoint is not None:
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(msg, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    body = resp.read().decode("utf-8").strip()
                    if body:
                        out_stream.write(body + "\n")
                        out_stream.flush()
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="ignore").strip()
                if body:
                    out_stream.write(body + "\n")
                else:
                    err = {
                        "jsonrpc": "2.0",
                        "id": msg.get("id") if isinstance(msg, dict) else None,
                        "error": {"code": -32000, "message": f"HTTP {exc.code}: {exc.reason}"},
                    }
                    out_stream.write(json.dumps(err, ensure_ascii=False) + "\n")
                out_stream.flush()
            continue

        assert mcp is not None
        resp_obj, _ = mcp.handle_jsonrpc(msg)
        if resp_obj is not None:
            out_stream.write(json.dumps(resp_obj, ensure_ascii=False) + "\n")
            out_stream.flush()
    return 0
