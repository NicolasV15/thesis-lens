"""Command-line interface for thesis-lens."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .checks import run_external_checks
from .config import load_config
from .mcp_server import run_stdio_server
from .parser import parse_thesis
from .pdf_assets import AssetManager
from .server import ThesisLensServer, ThesisWorkspace


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="thesis-lens",
        description="Read-only LaTeX thesis dynamic aggregation and inspection workbench.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Start local read-only HTTP + SSE workbench server.")
    serve.add_argument("--root", type=Path, default=None, help="Target LaTeX root or project directory.")
    serve.add_argument("--config", type=Path, default=None, help="Path to thesis-lens.yaml.")
    serve.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1).")
    serve.add_argument("--port", type=int, default=18180, help="Port (default: 18180).")
    serve.add_argument("--cache-dir", type=Path, default=None, help="Override external cache directory.")
    serve.add_argument("--no-watch", action="store_true", help="Disable SSE file-change watcher.")

    inspect_cmd = sub.add_parser("inspect", help="Parse thesis read-only and print summary or JSON.")
    inspect_cmd.add_argument("--root", type=Path, default=None, help="Target LaTeX root or project directory.")
    inspect_cmd.add_argument("--config", type=Path, default=None, help="Path to thesis-lens.yaml.")
    inspect_cmd.add_argument("--cache-dir", type=Path, default=None, help="Override external cache directory.")
    inspect_cmd.add_argument("--json", action="store_true", help="Output full inspection JSON.")
    inspect_cmd.add_argument(
        "--render-all",
        action="store_true",
        help="Render all figure PDFs at 180 dpi into external cache and report render counts.",
    )
    inspect_cmd.add_argument(
        "--run-checks",
        action="store_true",
        help="Execute configured read-only external checks.",
    )

    mcp_cmd = sub.add_parser("mcp", help="Run JSON-RPC 2.0 MCP server over stdio.")
    mcp_cmd.add_argument("--root", type=Path, default=None, help="Target LaTeX root or project directory.")
    mcp_cmd.add_argument("--config", type=Path, default=None, help="Path to thesis-lens.yaml.")
    mcp_cmd.add_argument("--cache-dir", type=Path, default=None, help="Override external cache directory.")
    mcp_cmd.add_argument(
        "--server-url",
        default=None,
        help="Optional running thesis-lens HTTP URL (e.g. http://127.0.0.1:18180) to proxy MCP calls and share live browser SSE.",
    )
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.command == "mcp":
        if args.server_url:
            return run_stdio_server(server_url=args.server_url)
        config = load_config(root=args.root, config_path=args.config, cache_dir=args.cache_dir)
        workspace = ThesisWorkspace(config, watch=False)
        try:
            return run_stdio_server(workspace=workspace)
        finally:
            workspace.close()

    config = load_config(root=args.root, config_path=args.config, cache_dir=args.cache_dir)

    if args.command == "serve":
        server = ThesisLensServer(
            config=config,
            host=args.host,
            port=args.port,
            watch=not args.no_watch,
        )
        print(
            f"thesis-lens {__version__} serving {config.name} (read-only)\n"
            f"  URL:       http://{args.host}:{server.bound_port}\n"
            f"  TeX root:  {config.tex_root}\n"
            f"  Cache dir: {config.cache_dir}",
            flush=True,
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down thesis-lens.", flush=True)
            server.close()
        return 0

    if args.command == "inspect":
        asset_manager = AssetManager(config)
        snapshot = parse_thesis(config, asset_manager)
        render_report = None
        if args.render_all:
            rendered_figs = 0
            rendered_assets = 0
            total_assets = 0
            failed_assets: List[str] = []
            for fig in snapshot["figures"]:
                fig_ok = True
                for asset in fig["assets"]:
                    total_assets += 1
                    p = Path(asset["path"]) if asset.get("path") else None
                    if not p or not p.is_file():
                        fig_ok = False
                        failed_assets.append(asset.get("raw_target", "unknown"))
                        continue
                    try:
                        out_path, _ = asset_manager.render_asset(p, dpi=180)
                        if out_path.is_file() and out_path.stat().st_size > 0:
                            rendered_assets += 1
                        else:
                            fig_ok = False
                            failed_assets.append(asset["rel_path"])
                    except Exception as exc:
                        fig_ok = False
                        failed_assets.append(f"{asset.get('rel_path')}: {exc}")
                if fig_ok and fig["assets"]:
                    rendered_figs += 1
            render_report = {
                "figures_rendered": rendered_figs,
                "figures_total": len(snapshot["figures"]),
                "assets_rendered": rendered_assets,
                "assets_total": total_assets,
                "failed": failed_assets,
            }

        checks_report = run_external_checks(config) if args.run_checks else None

        if args.json:
            payload = {
                "project": snapshot["project"],
                "summary": snapshot["summary"],
                "chapters": snapshot["chapters"],
                "todos": snapshot["todos"],
                "orphan_figure_count": len(snapshot["orphan_figures"]),
                "render_report": render_report,
                "external_checks": checks_report,
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            s = snapshot["summary"]
            print(f"Project:   {config.name}")
            print(f"TeX root:  {config.tex_root}")
            print(f"Cache dir: {config.cache_dir}")
            print(
                f"Counts:    chapters={s['chapter_count']}, sections={s['section_count']}, "
                f"figures={s['figure_count']} (assets={s['figure_asset_count']}, orphans={s['orphan_figure_count']}, stale={s['stale_figure_count']}), "
                f"tables={s['table_count']}, equations={s['equation_count']}, "
                f"bib={s['bib_entry_count']}, todos={s['todo_count']}"
            )
            if render_report is not None:
                print(
                    f"Renders:   figures={render_report['figures_rendered']}/{render_report['figures_total']}, "
                    f"assets={render_report['assets_rendered']}/{render_report['assets_total']}"
                )
            if checks_report is not None:
                for chk in checks_report:
                    print(f"Check:     [{chk['status'].upper()}] {chk['name']} ({chk['duration_ms']}ms) - {chk['summary']}")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
