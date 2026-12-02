"""Configuration loading and path resolution for thesis-lens."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

DEFAULT_TODO_MACROS = ["pendingdata", "todo", "TODO"]
DEFAULT_CONFIG_NAMES = ("thesis-lens.yaml", "thesis-lens.yml")


@dataclass(frozen=True)
class ChapterBudget:
    min_chars: Optional[int] = None
    max_chars: Optional[int] = None


@dataclass(frozen=True)
class ExternalCheckConfig:
    name: str
    cmd: Tuple[str, ...]
    timeout: int = 60
    cwd: Optional[Path] = None


@dataclass(frozen=True)
class ThesisConfig:
    name: str
    tex_root: Path
    main_tex: str
    config_path: Optional[Path]
    config_dir: Path
    cache_dir: Path
    overlay_file: Optional[Path] = None
    figure_source_dirs: Tuple[Path, ...] = ()
    todo_macros: Tuple[str, ...] = tuple(DEFAULT_TODO_MACROS)
    custom_dict_files: Tuple[Path, ...] = ()
    chapter_budgets: Dict[str, ChapterBudget] = field(default_factory=dict)
    external_checks: Tuple[ExternalCheckConfig, ...] = ()

    @property
    def main_tex_path(self) -> Path:
        return (self.tex_root / self.main_tex).resolve()

    @property
    def overlay_path(self) -> Path:
        if self.overlay_file is not None:
            return self.overlay_file
        return (self.cache_dir / "overlay.json").resolve()

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "tex_root": str(self.tex_root),
            "main_tex": self.main_tex,
            "config_path": str(self.config_path) if self.config_path else None,
            "cache_dir": str(self.cache_dir),
            "overlay_path": str(self.overlay_path),
            "figure_source_dirs": [str(p) for p in self.figure_source_dirs],
            "todo_macros": list(self.todo_macros),
            "chapter_budgets": {
                k: {"min_chars": v.min_chars, "max_chars": v.max_chars}
                for k, v in self.chapter_budgets.items()
            },
            "external_checks": [
                {"name": c.name, "cmd": list(c.cmd), "timeout": c.timeout}
                for c in self.external_checks
            ],
        }


def compute_cache_dir(tex_root: Path, override: Optional[Path] = None) -> Path:
    """Return an external cache directory outside the target repository."""
    if override is not None:
        base = override.expanduser().resolve()
    elif os.environ.get("THESIS_LENS_CACHE_DIR"):
        base = Path(os.environ["THESIS_LENS_CACHE_DIR"]).expanduser().resolve()
    else:
        base = Path.home() / ".cache" / "thesis-lens"
    digest = hashlib.sha256(str(tex_root.resolve()).encode("utf-8")).hexdigest()[:16]
    return base / digest


def _detect_main_tex(tex_root: Path) -> str:
    candidate = tex_root / "main.tex"
    if candidate.is_file():
        return "main.tex"
    tex_files = sorted(tex_root.glob("*.tex"))
    docclass_re = re.compile(r"^\s*\\documentclass\b", re.MULTILINE)
    for path in tex_files:
        try:
            head = path.read_text(encoding="utf-8", errors="ignore")[:8192]
        except OSError:
            continue
        if docclass_re.search(head):
            return path.name
    if tex_files:
        return tex_files[0].name
    raise FileNotFoundError(f"No .tex entrypoint found under {tex_root}")


def _resolve_rel(base: Path, raw: str) -> Path:
    p = Path(raw).expanduser()
    if p.is_absolute():
        return p.resolve()
    return (base / p).resolve()


def _discover_config(root: Path) -> Optional[Path]:
    for name in DEFAULT_CONFIG_NAMES:
        direct = root / name
        if direct.is_file():
            return direct.resolve()
    return None


def load_config(
    root: Optional[Path] = None,
    config_path: Optional[Path] = None,
    cache_dir: Optional[Path] = None,
) -> ThesisConfig:
    """Load declarative thesis-lens.yaml or zero-config defaults for a LaTeX root."""
    resolved_cfg: Optional[Path] = None
    if config_path is not None:
        resolved_cfg = Path(config_path).expanduser().resolve()
        if not resolved_cfg.is_file():
            raise FileNotFoundError(f"Config file not found: {resolved_cfg}")
    elif root is not None:
        resolved_cfg = _discover_config(Path(root).expanduser().resolve())

    if resolved_cfg is not None:
        raw_data = yaml.safe_load(resolved_cfg.read_text(encoding="utf-8")) or {}
        if not isinstance(raw_data, dict):
            raise ValueError(f"Invalid YAML root in {resolved_cfg}")
        proj = raw_data.get("project", raw_data)
        if not isinstance(proj, dict):
            raise ValueError(f"Invalid 'project' section in {resolved_cfg}")

        cfg_dir = resolved_cfg.parent
        raw_tex_root = proj.get("tex_root")
        if raw_tex_root:
            tex_root = _resolve_rel(cfg_dir, str(raw_tex_root))
        elif root is not None:
            tex_root = Path(root).expanduser().resolve()
        else:
            tex_root = cfg_dir.resolve()

        if not tex_root.is_dir():
            raise FileNotFoundError(f"tex_root directory not found: {tex_root}")

        main_tex = str(proj.get("main_tex") or _detect_main_tex(tex_root))
        name = str(proj.get("name") or tex_root.name)

        fig_src_dirs: List[Path] = []
        for item in proj.get("figure_source_dirs") or []:
            p = _resolve_rel(cfg_dir, str(item))
            if p.exists():
                fig_src_dirs.append(p)

        todo_raw = proj.get("todo_macros")
        if isinstance(todo_raw, list) and todo_raw:
            todo_macros = tuple(str(m).lstrip("\\").strip() for m in todo_raw if str(m).strip())
        else:
            todo_macros = tuple(DEFAULT_TODO_MACROS)

        custom_dicts: List[Path] = []
        for item in proj.get("custom_dict_files") or []:
            p = _resolve_rel(cfg_dir, str(item))
            if p.is_file():
                custom_dicts.append(p)

        budgets: Dict[str, ChapterBudget] = {}
        raw_budgets = proj.get("chapter_budgets") or {}
        if isinstance(raw_budgets, dict):
            for key, val in raw_budgets.items():
                if isinstance(val, dict):
                    min_c = val.get("min_chars")
                    max_c = val.get("max_chars")
                    budgets[str(key)] = ChapterBudget(
                        min_chars=int(min_c) if min_c is not None else None,
                        max_chars=int(max_c) if max_c is not None else None,
                    )

        checks: List[ExternalCheckConfig] = []
        for entry in proj.get("external_checks") or []:
            if not isinstance(entry, dict):
                continue
            cmd_val = entry.get("cmd")
            if not isinstance(cmd_val, list) or not cmd_val:
                continue
            check_cwd = _resolve_rel(cfg_dir, str(entry["cwd"])) if entry.get("cwd") else cfg_dir
            checks.append(
                ExternalCheckConfig(
                    name=str(entry.get("name") or cmd_val[0]),
                    cmd=tuple(str(part) for part in cmd_val),
                    timeout=int(entry.get("timeout") or 60),
                    cwd=check_cwd,
                )
            )

        ext_cache = compute_cache_dir(tex_root, cache_dir)
        overlay_file: Optional[Path] = None
        if proj.get("overlay_file"):
            cand = _resolve_rel(cfg_dir, str(proj["overlay_file"]))
            try:
                cand.relative_to(tex_root.resolve())
                raise ValueError(f"overlay_file must live outside tex_root ({tex_root})")
            except ValueError as exc:
                if "must live outside" in str(exc):
                    raise
            overlay_file = cand
        return ThesisConfig(
            name=name,
            tex_root=tex_root,
            main_tex=main_tex,
            config_path=resolved_cfg,
            config_dir=cfg_dir,
            cache_dir=ext_cache,
            overlay_file=overlay_file,
            figure_source_dirs=tuple(fig_src_dirs),
            todo_macros=todo_macros,
            custom_dict_files=tuple(custom_dicts),
            chapter_budgets=budgets,
            external_checks=tuple(checks),
        )

    if root is None:
        raise ValueError("Either --root or --config must be provided.")

    tex_root = Path(root).expanduser().resolve()
    if not tex_root.is_dir():
        raise FileNotFoundError(f"Root directory not found: {tex_root}")

    main_tex = _detect_main_tex(tex_root)
    ext_cache = compute_cache_dir(tex_root, cache_dir)
    return ThesisConfig(
        name=tex_root.name,
        tex_root=tex_root,
        main_tex=main_tex,
        config_path=None,
        config_dir=tex_root,
        cache_dir=ext_cache,
    )
