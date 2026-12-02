"""Strictly read-only local HTTP + SSE workbench server for thesis-lens."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import queue
import threading
import time
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from . import __version__
from .analytics import compute_analytics, compute_citation_analytics, query_kwic
from .checks import run_external_checks
from .config import ThesisConfig
from .git_history import compute_git_evolution
from .graph import compute_reference_graph
from .parser import parse_thesis, search_thesis_numbers_and_text
from .pdf_assets import AssetManager


def locate_web_dist() -> Optional[Path]:
    """Locate built SPA assets under web/dist relative to package or repository root."""
    pkg_dir = Path(__file__).resolve().parent
    candidates = [
        pkg_dir.parent.parent / "web" / "dist",
        pkg_dir / "web_dist",
        Path.cwd() / "web" / "dist",
    ]
    for cand in candidates:
        if (cand / "index.html").is_file():
            return cand.resolve()
    return None


class ThesisWorkspace:
    """Thread-safe read-only workspace state with background file-change watcher & SSE fanout."""

    def __init__(self, config: ThesisConfig, watch: bool = True, poll_interval: float = 1.0):
        self.config = config
        self.asset_manager = AssetManager(config)
        self._lock = threading.RLock()
        self._snapshot: Dict[str, Any] = {}
        self._checks_cache: Optional[List[Dict[str, Any]]] = None
        self._analytics_cache: Dict[str, Dict[str, Any]] = {}
        self._citations_cache: Optional[Dict[str, Any]] = None
        self._evolution_cache: Optional[Dict[str, Any]] = None
        self._graph_cache: Optional[Dict[str, Any]] = None
        self._fingerprint: str = ""
        self._updated_at: str = ""
        self._revision: int = 0
        self._subscribers: List[queue.Queue[str]] = []
        self._sub_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._watch = watch
        self._poll_interval = poll_interval
        self._watcher_thread: Optional[threading.Thread] = None

        self.refresh_snapshot(force=True)
        if self._watch:
            self._watcher_thread = threading.Thread(
                target=self._watch_loop, name="thesis-lens-watcher", daemon=True
            )
            self._watcher_thread.start()

    def _collect_fingerprint(self) -> str:
        """Compute lightweight read-only mtime/size fingerprint across watched dirs."""
        entries: List[str] = []

        def _scan_dir(root: Path, exts: Tuple[str, ...]) -> None:
            if not root.is_dir():
                return
            for dirpath, dirs, filenames in os.walk(root):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
                for fname in sorted(filenames):
                    if exts and not fname.lower().endswith(exts):
                        continue
                    p = Path(dirpath) / fname
                    try:
                        st = p.stat()
                        entries.append(f"{p}:{st.st_mtime_ns}:{st.st_size}")
                    except OSError:
                        continue

        _scan_dir(self.config.tex_root, (".tex", ".bib", ".pdf", ".png", ".jpg", ".jpeg", ".svg", ".eps"))
        for src_dir in self.config.figure_source_dirs:
            _scan_dir(src_dir, (".py", ".svg", ".m", ".r", ".tikz", ".drawio"))
        if self.config.config_path and self.config.config_path.is_file():
            try:
                st = self.config.config_path.stat()
                entries.append(f"{self.config.config_path}:{st.st_mtime_ns}:{st.st_size}")
            except OSError:
                pass
        return hashlib.sha1("\n".join(entries).encode("utf-8")).hexdigest()

    def refresh_snapshot(self, force: bool = False) -> bool:
        fp = self._collect_fingerprint()
        with self._lock:
            if not force and fp == self._fingerprint and self._snapshot:
                return False
            snap = parse_thesis(self.config, self.asset_manager)
            self._snapshot = snap
            self._fingerprint = fp
            self._revision += 1
            self._updated_at = datetime.now(timezone.utc).isoformat()
            self._checks_cache = None
            self._analytics_cache = {}
            self._citations_cache = None
            self._evolution_cache = None
            self._graph_cache = None
            return True

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return self._snapshot

    def get_meta(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "revision": self._revision,
                "updated_at": self._updated_at,
                "fingerprint": self._fingerprint,
            }

    def get_checks(self, refresh: bool = False) -> List[Dict[str, Any]]:
        with self._lock:
            if not refresh and self._checks_cache is not None:
                return self._checks_cache
        results = run_external_checks(self.config)
        with self._lock:
            self._checks_cache = results
        return results

    def get_analytics(self, scope: str = "all") -> Dict[str, Any]:
        with self._lock:
            cached = self._analytics_cache.get(scope)
            if cached is not None:
                return cached
            snap = self._snapshot
        result = compute_analytics(snap, self.config, scope=scope)
        with self._lock:
            self._analytics_cache[scope] = result
        return result

    def get_kwic(self, word: str, scope: str = "all") -> Dict[str, Any]:
        snap = self.get_snapshot()
        return query_kwic(snap, word=word, scope=scope)

    def get_citations(self) -> Dict[str, Any]:
        with self._lock:
            if self._citations_cache is not None:
                return self._citations_cache
            snap = self._snapshot
        result = compute_citation_analytics(snap)
        with self._lock:
            self._citations_cache = result
        return result

    def get_evolution(self) -> Dict[str, Any]:
        with self._lock:
            if self._evolution_cache is not None:
                return self._evolution_cache
            summary = self._snapshot.get("summary")
        result = compute_git_evolution(self.config, current_summary=summary)
        with self._lock:
            self._evolution_cache = result
        return result

    def get_graph(self) -> Dict[str, Any]:
        with self._lock:
            if self._graph_cache is not None:
                return self._graph_cache
            snap = self._snapshot
        result = compute_reference_graph(snap)
        with self._lock:
            self._graph_cache = result
        return result

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=32)
        with self._sub_lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._sub_lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def broadcast(self, event_name: str, payload: Dict[str, Any]) -> None:
        msg = f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        with self._sub_lock:
            for q in list(self._subscribers):
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    pass

    def _watch_loop(self) -> None:
        while not self._stop_event.wait(self._poll_interval):
            try:
                changed = self.refresh_snapshot(force=False)
                if changed:
                    self.broadcast("reload", self.get_meta())
            except Exception:
                # Never crash watcher on transient mid-save TeX edits
                continue

    def close(self) -> None:
        self._stop_event.set()
        if self._watcher_thread and self._watcher_thread.is_alive():
            self._watcher_thread.join(timeout=2.0)


def _make_handler(workspace: ThesisWorkspace, web_dist: Optional[Path]):
    class ThesisLensHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep terminal output quiet unless debugging
            if os.environ.get("THESIS_LENS_DEBUG"):
                super().log_message(format, *args)

        def _send_json(self, payload: Any, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _send_method_not_allowed(self) -> None:
            self._send_json(
                {"error": "thesis-lens is strictly read-only; only GET and HEAD are allowed."},
                status=HTTPStatus.METHOD_NOT_ALLOWED,
            )

        def do_POST(self) -> None:
            self._send_method_not_allowed()

        def do_PUT(self) -> None:
            self._send_method_not_allowed()

        def do_DELETE(self) -> None:
            self._send_method_not_allowed()

        def do_PATCH(self) -> None:
            self._send_method_not_allowed()

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            params = parse_qs(parsed.query)

            if path == "/api/health":
                meta = workspace.get_meta()
                self._send_json(
                    {
                        "status": "ok",
                        "version": __version__,
                        "read_only": True,
                        "project": workspace.config.name,
                        "tex_root": str(workspace.config.tex_root),
                        **meta,
                    }
                )
                return

            if path == "/api/overview":
                if params.get("refresh", ["0"])[0] == "1":
                    workspace.refresh_snapshot(force=True)
                snap = workspace.get_snapshot()
                meta = workspace.get_meta()
                self._send_json(
                    {
                        "project": snap["project"],
                        "summary": snap["summary"],
                        "chapters": snap["chapters"],
                        "todos": snap["todos"],
                        "bib_summary": {
                            "entry_count": snap["bib"]["entry_count"],
                            "cited_count": snap["bib"]["cited_count"],
                            "uncited_count": len(snap["bib"]["uncited_keys"]),
                            "missing_count": len(snap["bib"]["missing_keys"]),
                            "missing_keys": snap["bib"]["missing_keys"],
                        },
                        "external_checks_configured": len(workspace.config.external_checks),
                        **meta,
                    }
                )
                return

            if path == "/api/figures":
                snap = workspace.get_snapshot()
                self._send_json(
                    {
                        "figures": snap["figures"],
                        "orphan_figures": snap["orphan_figures"],
                        "chapters": [
                            {"id": c["id"], "number": c["number"], "title": c["title"]}
                            for c in snap["chapters"]
                            if c["figure_count"] > 0
                        ],
                        **workspace.get_meta(),
                    }
                )
                return

            if path == "/api/figures/image":
                asset_id = params.get("asset_id", [""])[0]
                dpi_raw = params.get("dpi", ["180"])[0]
                try:
                    dpi = int(dpi_raw)
                except ValueError:
                    dpi = 180
                asset_path = workspace.asset_manager.get_registered_path(asset_id)
                if asset_path is None or not asset_path.is_file():
                    self._send_json({"error": "Figure asset not found"}, status=404)
                    return
                try:
                    rendered_path, mime = workspace.asset_manager.render_asset(asset_path, dpi=dpi)
                    data = rendered_path.read_bytes()
                except Exception as exc:
                    self._send_json({"error": f"Failed to render asset: {exc}"}, status=500)
                    return
                etag = f'"{asset_id}-{dpi}-{rendered_path.stat().st_mtime_ns}"'
                if self.headers.get("If-None-Match") == etag:
                    self.send_response(HTTPStatus.NOT_MODIFIED)
                    self.send_header("ETag", etag)
                    self.end_headers()
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "private, max-age=60")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)
                return

            if path == "/api/tables":
                snap = workspace.get_snapshot()
                self._send_json(
                    {
                        "tables": snap["tables"],
                        "chapters": [
                            {"id": c["id"], "number": c["number"], "title": c["title"]}
                            for c in snap["chapters"]
                            if c["table_count"] > 0
                        ],
                        **workspace.get_meta(),
                    }
                )
                return

            if path == "/api/search":
                q = params.get("q", [""])[0]
                scope = params.get("scope", ["all"])[0]
                if scope not in ("all", "tables", "prose"):
                    scope = "all"
                snap = workspace.get_snapshot()
                res = search_thesis_numbers_and_text(snap, q, scope=scope)
                self._send_json(res)
                return

            if path == "/api/checks":
                refresh = params.get("refresh", ["0"])[0] == "1"
                results = workspace.get_checks(refresh=refresh)
                self._send_json({"checks": results, **workspace.get_meta()})
                return

            if path == "/api/analytics":
                scope = params.get("scope", ["all"])[0] or "all"
                res = workspace.get_analytics(scope=scope)
                self._send_json({**res, **workspace.get_meta()})
                return

            if path == "/api/kwic":
                word = params.get("word", [""])[0]
                scope = params.get("scope", ["all"])[0] or "all"
                res = workspace.get_kwic(word=word, scope=scope)
                self._send_json({**res, **workspace.get_meta()})
                return

            if path == "/api/citations":
                res = workspace.get_citations()
                self._send_json({**res, **workspace.get_meta()})
                return

            if path == "/api/evolution":
                res = workspace.get_evolution()
                self._send_json({**res, **workspace.get_meta()})
                return

            if path == "/api/graph":
                res = workspace.get_graph()
                self._send_json({**res, **workspace.get_meta()})
                return

            if path == "/api/events":
                self._handle_sse()
                return

            # Static SPA files
            self._serve_static(path)

        def _handle_sse(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            if self.command == "HEAD":
                return

            q = workspace.subscribe()
            try:
                ready_payload = json.dumps(workspace.get_meta(), ensure_ascii=False)
                self.wfile.write(f"event: ready\ndata: {ready_payload}\n\n".encode("utf-8"))
                self.wfile.flush()
                while not workspace._stop_event.is_set():
                    try:
                        msg = q.get(timeout=15.0)
                        self.wfile.write(msg.encode("utf-8"))
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                workspace.unsubscribe(q)

        def _serve_static(self, req_path: str) -> None:
            if web_dist is None:
                msg = (
                    "<h1>thesis-lens API is running</h1>"
                    "<p>Frontend bundle not found. Run <code>pnpm --dir web build</code>.</p>"
                ).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(msg)
                return

            rel = req_path.lstrip("/") or "index.html"
            candidate = (web_dist / rel).resolve()
            try:
                candidate.relative_to(web_dist)
            except ValueError:
                self._send_json({"error": "Forbidden"}, status=403)
                return

            if not candidate.is_file():
                candidate = web_dist / "index.html"

            mime, _ = mimetypes.guess_type(str(candidate))
            data = candidate.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            if candidate.name == "index.html":
                self.send_header("Cache-Control", "no-store")
            else:
                self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

    return ThesisLensHandler


class ThesisLensServer:
    """Managed local HTTP server wrapper for CLI and tests."""

    def __init__(
        self,
        config: ThesisConfig,
        host: str = "127.0.0.1",
        port: int = 18180,
        watch: bool = True,
        poll_interval: float = 1.0,
        web_dist: Optional[Path] = None,
    ):
        self.config = config
        self.host = host
        self.port = port
        self.workspace = ThesisWorkspace(config, watch=watch, poll_interval=poll_interval)
        self.web_dist = web_dist if web_dist is not None else locate_web_dist()
        handler_cls = _make_handler(self.workspace, self.web_dist)
        self.httpd = ThreadingHTTPServer((host, port), handler_cls)
        self.httpd.daemon_threads = True
        self.bound_port = self.httpd.server_address[1]

    def serve_forever(self) -> None:
        try:
            self.httpd.serve_forever()
        finally:
            self.close()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.workspace.close()
