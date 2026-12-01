"""PDF/image asset inspection, incremental pdftoppm rendering, source attribution, and orphan checks."""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .config import ThesisConfig

PT_TO_MM = 25.4 / 72.0
IMAGE_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")
SOURCE_EXTS = (".py", ".svg", ".m", ".r", ".tikz", ".drawio")
PREFIX_STRIP_RE = re.compile(r"^(?:plot_|gen_|draw_|make_|render_|fig_|figure_|ch\d+_)", re.IGNORECASE)
PAGE_SIZE_RE = re.compile(r"Page size:\s*([0-9.]+)\s*x\s*([0-9.]+)\s*pts")
PAGE_ROT_RE = re.compile(r"Page rot:\s*(-?\d+)")
PAGES_RE = re.compile(r"Pages:\s*(\d+)")

MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".pdf": "image/png",
}


def compute_asset_id(path: Path) -> str:
    return hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:16]


def _read_png_size(path: Path) -> Optional[Tuple[float, float]]:
    try:
        with path.open("rb") as f:
            header = f.read(24)
        if len(header) >= 24 and header[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", header[16:24])
            return float(w), float(h)
    except OSError:
        return None
    return None


def _read_jpeg_size(path: Path) -> Optional[Tuple[float, float]]:
    try:
        with path.open("rb") as f:
            data = f.read(65536)
        if not data.startswith(b"\xff\xd8"):
            return None
        i = 2
        n = len(data)
        while i + 9 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return float(w), float(h)
            if i + 4 >= n:
                break
            seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
            if seg_len < 2:
                break
            i += 2 + seg_len
    except OSError:
        return None
    return None


def _read_svg_size(path: Path) -> Optional[Tuple[float, float]]:
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:2048]
    except OSError:
        return None
    vb = re.search(r'viewBox\s*=\s*["\']\s*[0-9.-]+\s+[0-9.-]+\s+([0-9.]+)\s+([0-9.]+)\s*["\']', head)
    if vb:
        return float(vb.group(1)), float(vb.group(2))
    wm = re.search(r'width\s*=\s*["\']([0-9.]+)', head)
    hm = re.search(r'height\s*=\s*["\']([0-9.]+)', head)
    if wm and hm:
        return float(wm.group(1)), float(hm.group(1))
    return None


def _probe_pdfinfo(path: Path) -> Dict[str, Any]:
    try:
        proc = subprocess.run(
            ["pdfinfo", str(path)],
            shell=False,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            return {}
        out = proc.stdout
        w_pt: Optional[float] = None
        h_pt: Optional[float] = None
        pages = 1
        rot = 0
        m_size = PAGE_SIZE_RE.search(out)
        if m_size:
            w_pt = float(m_size.group(1))
            h_pt = float(m_size.group(2))
        m_rot = PAGE_ROT_RE.search(out)
        if m_rot:
            rot = int(m_rot.group(1)) % 360
        if rot in (90, 270) and w_pt is not None and h_pt is not None:
            w_pt, h_pt = h_pt, w_pt
        m_pages = PAGES_RE.search(out)
        if m_pages:
            pages = int(m_pages.group(1))
        return {"width_pt": w_pt, "height_pt": h_pt, "pages": pages}
    except (OSError, subprocess.SubprocessError):
        return {}


class SourceIndex:
    """Indexes figure source files (.py, .svg, etc.) for attribution and staleness checks."""

    def __init__(self, source_dirs: Iterable[Path], config_dir: Path):
        self.config_dir = config_dir
        self.files: List[Dict[str, Any]] = []
        self._by_stem: Dict[str, List[Dict[str, Any]]] = {}
        self._by_norm_stem: Dict[str, List[Dict[str, Any]]] = {}
        self._py_contents: List[Tuple[Dict[str, Any], str]] = []

        for src_dir in source_dirs:
            if not src_dir.exists():
                continue
            for root, dirs, filenames in os.walk(src_dir):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
                for fname in sorted(filenames):
                    p = Path(root) / fname
                    ext = p.suffix.lower()
                    if ext not in SOURCE_EXTS:
                        continue
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    try:
                        rel = str(p.resolve().relative_to(config_dir.resolve()))
                    except ValueError:
                        rel = str(p.resolve())
                    info = {
                        "path": str(p.resolve()),
                        "rel_path": rel,
                        "name": fname,
                        "stem": p.stem.lower(),
                        "ext": ext,
                        "mtime": st.st_mtime,
                    }
                    self.files.append(info)
                    self._by_stem.setdefault(info["stem"], []).append(info)
                    norm = PREFIX_STRIP_RE.sub("", info["stem"])
                    if norm:
                        self._by_norm_stem.setdefault(norm, []).append(info)
                    if ext == ".py" and st.st_size <= 512 * 1024:
                        try:
                            text = p.read_text(encoding="utf-8", errors="ignore")
                            self._py_contents.append((info, text))
                        except OSError:
                            pass

    def match_asset(self, asset_path: Path, asset_mtime: float) -> List[Dict[str, Any]]:
        stem = asset_path.stem.lower()
        name = asset_path.name
        norm = PREFIX_STRIP_RE.sub("", stem)
        seen: Set[str] = set()
        matches: List[Dict[str, Any]] = []

        def _add(entry: Dict[str, Any], match_type: str) -> None:
            if entry["path"] in seen:
                return
            seen.add(entry["path"])
            delta = entry["mtime"] - asset_mtime
            matches.append(
                {
                    "rel_path": entry["rel_path"],
                    "name": entry["name"],
                    "ext": entry["ext"],
                    "match_type": match_type,
                    "source_mtime": entry["mtime"],
                    "is_stale": delta > 2.0,
                    "stale_delta_sec": round(delta, 1) if delta > 2.0 else 0.0,
                }
            )

        for entry in self._by_stem.get(stem, []):
            _add(entry, "exact_stem")
        if norm:
            for entry in self._by_norm_stem.get(norm, []):
                _add(entry, "normalized_stem")
        for entry, text in self._py_contents:
            if name in text or (len(stem) >= 4 and stem in text):
                _add(entry, "script_reference")

        return matches


class AssetManager:
    """Manages strictly external caching of asset metadata and pdftoppm renders."""

    def __init__(self, config: ThesisConfig):
        self.config = config
        self.meta_dir = config.cache_dir / "meta"
        self.render_dir = config.cache_dir / "renders"
        self._lock_guard = threading.Lock()
        self._render_locks: Dict[str, threading.Lock] = {}
        self._asset_paths: Dict[str, Path] = {}

    def _ensure_cache_dirs(self) -> None:
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.render_dir.mkdir(parents=True, exist_ok=True)

    def _get_render_lock(self, key: str) -> threading.Lock:
        with self._lock_guard:
            lock = self._render_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._render_locks[key] = lock
            return lock

    def register_asset(self, path: Path) -> str:
        resolved = path.resolve()
        asset_id = compute_asset_id(resolved)
        self._asset_paths[asset_id] = resolved
        return asset_id

    def get_registered_path(self, asset_id: str) -> Optional[Path]:
        return self._asset_paths.get(asset_id)

    def resolve_figure_path(
        self,
        raw_target: str,
        tex_dir: Path,
        graphics_paths: List[Path],
        graphics_exts: List[str],
    ) -> Optional[Path]:
        clean = raw_target.strip().strip('"').strip("'")
        if not clean:
            return None

        exts_to_try = list(dict.fromkeys([e if e.startswith(".") else f".{e}" for e in graphics_exts] + list(IMAGE_EXTS)))
        search_roots = list(dict.fromkeys([tex_dir, self.config.tex_root] + graphics_paths))

        raw_path = Path(clean)
        if raw_path.is_absolute():
            if raw_path.is_file():
                return raw_path.resolve()
            if not raw_path.suffix:
                for ext in exts_to_try:
                    cand = raw_path.with_suffix(ext)
                    if cand.is_file():
                        return cand.resolve()
            return None

        for base in search_roots:
            direct = base / clean
            if direct.is_file():
                return direct.resolve()
            if not direct.suffix:
                for ext in exts_to_try:
                    cand = Path(f"{direct}{ext}")
                    if cand.is_file():
                        return cand.resolve()
        return None

    def inspect_asset(self, path: Path) -> Dict[str, Any]:
        resolved = path.resolve()
        asset_id = self.register_asset(resolved)
        try:
            st = resolved.stat()
        except OSError:
            return {
                "asset_id": asset_id,
                "exists": False,
                "path": str(resolved),
                "rel_path": str(resolved),
                "ext": resolved.suffix.lower(),
            }

        try:
            rel_path = str(resolved.relative_to(self.config.tex_root.resolve()))
        except ValueError:
            rel_path = str(resolved)

        self._ensure_cache_dirs()
        meta_cache = self.meta_dir / f"{asset_id}.json"
        if meta_cache.is_file():
            try:
                cached = json.loads(meta_cache.read_text(encoding="utf-8"))
                if cached.get("mtime_ns") == st.st_mtime_ns and cached.get("size_bytes") == st.st_size:
                    cached["rel_path"] = rel_path
                    return cached
            except (OSError, json.JSONDecodeError):
                pass

        ext = resolved.suffix.lower()
        w_pt: Optional[float] = None
        h_pt: Optional[float] = None
        pages = 1
        if ext == ".pdf":
            info = _probe_pdfinfo(resolved)
            w_pt = info.get("width_pt")
            h_pt = info.get("height_pt")
            pages = info.get("pages", 1)
        elif ext == ".png":
            dims = _read_png_size(resolved)
            if dims:
                w_pt, h_pt = dims
        elif ext in (".jpg", ".jpeg"):
            dims = _read_jpeg_size(resolved)
            if dims:
                w_pt, h_pt = dims
        elif ext == ".svg":
            dims = _read_svg_size(resolved)
            if dims:
                w_pt, h_pt = dims

        w_mm = round(w_pt * PT_TO_MM, 1) if w_pt is not None else None
        h_mm = round(h_pt * PT_TO_MM, 1) if h_pt is not None else None
        aspect = round(w_pt / h_pt, 3) if (w_pt and h_pt and h_pt > 0) else None

        meta = {
            "asset_id": asset_id,
            "exists": True,
            "path": str(resolved),
            "rel_path": rel_path,
            "filename": resolved.name,
            "ext": ext,
            "size_bytes": st.st_size,
            "mtime": st.st_mtime,
            "mtime_ns": st.st_mtime_ns,
            "pages": pages,
            "width_pt": round(w_pt, 2) if w_pt is not None else None,
            "height_pt": round(h_pt, 2) if h_pt is not None else None,
            "width_mm": w_mm,
            "height_mm": h_mm,
            "aspect_ratio": aspect,
        }
        try:
            tmp_path = self.meta_dir / f"{asset_id}.{os.getpid()}.{threading.get_ident()}.tmp"
            tmp_path.write_text(json.dumps(meta), encoding="utf-8")
            os.replace(tmp_path, meta_cache)
        except OSError:
            pass
        return meta

    def render_asset(self, path: Path, dpi: int = 180) -> Tuple[Path, str]:
        """Return (image_file_path, mime_type), rendering PDF via pdftoppm into external cache."""
        resolved = path.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Asset file not found: {resolved}")

        ext = resolved.suffix.lower()
        if ext in (".png", ".jpg", ".jpeg", ".svg"):
            return resolved, MIME_BY_EXT[ext]
        if ext != ".pdf":
            raise ValueError(f"Unsupported asset format for rendering: {ext}")

        dpi = 300 if dpi >= 240 else 180
        st = resolved.stat()
        asset_id = compute_asset_id(resolved)
        self._ensure_cache_dirs()
        target = self.render_dir / f"{asset_id}_{st.st_mtime_ns}_{dpi}.png"
        if target.is_file() and target.stat().st_size > 0:
            return target, "image/png"

        lock = self._get_render_lock(f"{asset_id}:{dpi}")
        with lock:
            if target.is_file() and target.stat().st_size > 0:
                return target, "image/png"
            tmp_prefix = self.render_dir / f".tmp_{asset_id}_{os.getpid()}_{threading.get_ident()}_{int(time.time()*1000)}"
            tmp_png = Path(f"{tmp_prefix}.png")
            try:
                proc = subprocess.run(
                    [
                        "pdftoppm",
                        "-png",
                        "-r",
                        str(dpi),
                        "-f",
                        "1",
                        "-l",
                        "1",
                        "-singlefile",
                        str(resolved),
                        str(tmp_prefix),
                    ],
                    shell=False,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                if proc.returncode != 0 or not tmp_png.is_file() or tmp_png.stat().st_size == 0:
                    raise RuntimeError(f"pdftoppm failed ({proc.returncode}): {proc.stderr.strip()}")
                os.replace(tmp_png, target)
            finally:
                if tmp_png.exists():
                    try:
                        tmp_png.unlink()
                    except OSError:
                        pass
            return target, "image/png"

    def find_orphan_figures(
        self,
        referenced_paths: Set[Path],
        graphics_paths: List[Path],
    ) -> List[Dict[str, Any]]:
        orphans: List[Dict[str, Any]] = []
        seen: Set[Path] = set()
        for gp in graphics_paths:
            if not gp.is_dir():
                continue
            for root, dirs, filenames in os.walk(gp):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for fname in sorted(filenames):
                    p = (Path(root) / fname).resolve()
                    if p in seen or p.suffix.lower() not in IMAGE_EXTS:
                        continue
                    seen.add(p)
                    if p not in referenced_paths:
                        meta = self.inspect_asset(p)
                        orphans.append(meta)
        orphans.sort(key=lambda item: item.get("rel_path", ""))
        return orphans
