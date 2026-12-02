"""External declarative overlay storage (curation & review ledger) kept outside target tex_root."""

from __future__ import annotations

import copy
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

OVERLAY_VERSION = 1

VALID_FILE_ROLES = frozenset({"body", "frontmatter", "backmatter", "hidden"})
VALID_TARGET_TYPES = frozenset({"chapter", "figure", "table", "citation", "todo", "global"})
VALID_CATEGORIES = frozenset({"visual", "consistency", "prose", "structure", "blind_review"})
VALID_SEVERITIES = frozenset({"error", "warn", "suggestion"})
VALID_STATUSES = frozenset({"open", "resolved", "dismissed"})

FRONTMATTER_STEM_RE = re.compile(
    r"(?:^|[_-])(abstract|nomenclature|symbols?|abbreviations?|frontmatter|preface|dedication|notation)(?:$|[_-])",
    re.IGNORECASE,
)
BACKMATTER_STEM_RE = re.compile(
    r"(?:^|[_-])(acknowledgements?|acknowledgments?|achievements?|publications?|resume|cv|vita|backmatter|appendix)(?:$|[_-])",
    re.IGNORECASE,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def empty_overlay() -> Dict[str, Any]:
    return {
        "version": OVERLAY_VERSION,
        "updated_at": _now_iso(),
        "curation": {
            "file_roles": {},
            "display_titles": {},
            "exclude_files": [],
            "figure_tags": {},
            "compare_presets": [],
            "extra_stopwords": [],
            "term_aliases": {},
            "todo_overrides": {},
        },
        "reviews": [],
    }


def _lookup_file_map(mapping: Dict[str, Any], rel_file: str) -> Optional[Any]:
    if not mapping:
        return None
    if rel_file in mapping:
        return mapping[rel_file]
    p = Path(rel_file)
    if p.name in mapping:
        return mapping[p.name]
    if p.stem in mapping:
        return mapping[p.stem]
    return None


def infer_file_role(
    rel_file: str,
    zone: str,
    is_numbered: bool,
    curation: Optional[Dict[str, Any]] = None,
) -> str:
    """Resolve effective document role (body|frontmatter|backmatter|hidden)."""
    cur = curation or {}
    excludes = {str(x) for x in (cur.get("exclude_files") or [])}
    p = Path(rel_file)
    if rel_file in excludes or p.name in excludes or p.stem in excludes:
        return "hidden"

    explicit = _lookup_file_map(cur.get("file_roles") or {}, rel_file)
    if isinstance(explicit, str) and explicit in VALID_FILE_ROLES:
        return explicit

    stem = p.stem
    if FRONTMATTER_STEM_RE.search(stem) or zone == "frontmatter":
        return "frontmatter"
    if BACKMATTER_STEM_RE.search(stem) or zone == "backmatter":
        return "backmatter"
    if is_numbered or zone == "mainmatter":
        return "body"
    return "body"


def resolve_display_title(
    rel_file: str,
    parsed_title: str,
    curation: Optional[Dict[str, Any]] = None,
) -> str:
    cur = curation or {}
    override = _lookup_file_map(cur.get("display_titles") or {}, rel_file)
    if isinstance(override, str) and override.strip():
        return override.strip()
    return parsed_title


def resolve_figure_tags(
    fig: Dict[str, Any],
    curation: Optional[Dict[str, Any]] = None,
) -> List[str]:
    cur = curation or {}
    tag_map = cur.get("figure_tags") or {}
    candidates = [fig.get("label", ""), fig.get("id", ""), fig.get("number", "")]
    for lbl in fig.get("labels") or []:
        candidates.append(lbl)
    for asset in fig.get("assets") or []:
        candidates.append(asset.get("filename", ""))
        candidates.append(asset.get("rel_path", ""))
    tags: List[str] = []
    for key in candidates:
        if not key:
            continue
        vals = tag_map.get(key)
        if isinstance(vals, list):
            for t in vals:
                s = str(t).strip()
                if s and s not in tags:
                    tags.append(s)
    return tags


def resolve_todo_override(
    todo: Dict[str, Any],
    curation: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, str]]:
    cur = curation or {}
    overrides = cur.get("todo_overrides") or {}
    loc_key = f"{todo.get('file', '')}:{todo.get('line', '')}"
    for key in (todo.get("id", ""), loc_key):
        val = overrides.get(key)
        if isinstance(val, dict):
            out: Dict[str, str] = {}
            if val.get("title"):
                out["title"] = str(val["title"]).strip()
            if val.get("priority"):
                out["priority"] = str(val["priority"]).strip().upper()
            if out:
                return out
    return None


def validate_curation_patch(patch: Any) -> Dict[str, Any]:
    if not isinstance(patch, dict):
        raise ValueError("curation patch must be a JSON object")

    allowed = {
        "file_roles",
        "display_titles",
        "exclude_files",
        "figure_tags",
        "compare_presets",
        "extra_stopwords",
        "term_aliases",
        "todo_overrides",
    }
    unknown = set(patch.keys()) - allowed
    if unknown:
        raise ValueError(f"Unknown curation keys: {sorted(unknown)}")

    clean: Dict[str, Any] = {}

    if "file_roles" in patch:
        fr = patch["file_roles"]
        if not isinstance(fr, dict):
            raise ValueError("file_roles must be an object mapping file -> role")
        out_fr: Dict[str, str] = {}
        for k, v in fr.items():
            role = str(v).strip().lower()
            if role not in VALID_FILE_ROLES:
                raise ValueError(f"Invalid file role '{v}' for '{k}'; allowed: {sorted(VALID_FILE_ROLES)}")
            out_fr[str(k).strip()] = role
        clean["file_roles"] = out_fr

    if "display_titles" in patch:
        dt = patch["display_titles"]
        if not isinstance(dt, dict):
            raise ValueError("display_titles must be an object mapping file -> title")
        clean["display_titles"] = {str(k).strip(): str(v).strip() for k, v in dt.items() if str(k).strip()}

    if "exclude_files" in patch:
        ef = patch["exclude_files"]
        if not isinstance(ef, list):
            raise ValueError("exclude_files must be a list of file paths")
        clean["exclude_files"] = list(dict.fromkeys(str(x).strip() for x in ef if str(x).strip()))

    if "figure_tags" in patch:
        ft = patch["figure_tags"]
        if not isinstance(ft, dict):
            raise ValueError("figure_tags must be an object mapping figure key -> list of tags")
        out_ft: Dict[str, List[str]] = {}
        for k, v in ft.items():
            if not isinstance(v, list):
                raise ValueError(f"figure_tags['{k}'] must be a list of strings")
            out_ft[str(k).strip()] = list(dict.fromkeys(str(t).strip() for t in v if str(t).strip()))
        clean["figure_tags"] = out_ft

    if "compare_presets" in patch:
        cp = patch["compare_presets"]
        if not isinstance(cp, list):
            raise ValueError("compare_presets must be a list of preset objects")
        out_cp: List[Dict[str, Any]] = []
        for idx, item in enumerate(cp):
            if not isinstance(item, dict):
                raise ValueError(f"compare_presets[{idx}] must be an object")
            figs = item.get("figures")
            if not isinstance(figs, list) or len(figs) < 2 or len(figs) > 4:
                raise ValueError(f"compare_presets[{idx}].figures must contain 2 to 4 figure identifiers")
            title = str(item.get("title") or "").strip()
            if not title:
                raise ValueError(f"compare_presets[{idx}].title is required")
            pid = str(item.get("id") or f"preset-{idx + 1}").strip()
            out_cp.append(
                {
                    "id": pid,
                    "title": title,
                    "figures": [str(f).strip() for f in figs if str(f).strip()],
                }
            )
        clean["compare_presets"] = out_cp

    if "extra_stopwords" in patch:
        sw = patch["extra_stopwords"]
        if not isinstance(sw, list):
            raise ValueError("extra_stopwords must be a list of strings")
        clean["extra_stopwords"] = list(dict.fromkeys(str(w).strip() for w in sw if str(w).strip()))

    if "term_aliases" in patch:
        ta = patch["term_aliases"]
        if not isinstance(ta, dict):
            raise ValueError("term_aliases must be an object mapping alias -> canonical term")
        clean["term_aliases"] = {
            str(k).strip(): str(v).strip()
            for k, v in ta.items()
            if str(k).strip() and str(v).strip()
        }

    if "todo_overrides" in patch:
        to = patch["todo_overrides"]
        if not isinstance(to, dict):
            raise ValueError("todo_overrides must be an object")
        out_to: Dict[str, Dict[str, str]] = {}
        for k, v in to.items():
            if not isinstance(v, dict):
                raise ValueError(f"todo_overrides['{k}'] must be an object")
            entry: Dict[str, str] = {}
            if v.get("title") is not None:
                entry["title"] = str(v["title"]).strip()
            if v.get("priority") is not None:
                prio = str(v["priority"]).strip().upper()
                if prio and prio not in ("P0", "P1", "P2", "P3"):
                    raise ValueError(f"Invalid todo priority '{prio}'; allowed: P0, P1, P2, P3")
                entry["priority"] = prio
            out_to[str(k).strip()] = entry
        clean["todo_overrides"] = out_to

    return clean


def validate_review_item(item: Any, fallback_id: str) -> Dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError("Each review item must be an object")

    target_type = str(item.get("target_type") or "").strip().lower()
    if target_type not in VALID_TARGET_TYPES:
        raise ValueError(f"Invalid target_type '{target_type}'; allowed: {sorted(VALID_TARGET_TYPES)}")

    target_id = str(item.get("target_id") or "").strip()
    if not target_id:
        raise ValueError("Review target_id must be a non-empty string")

    category = str(item.get("category") or "consistency").strip().lower()
    if category not in VALID_CATEGORIES:
        raise ValueError(f"Invalid category '{category}'; allowed: {sorted(VALID_CATEGORIES)}")

    severity = str(item.get("severity") or "warn").strip().lower()
    if severity not in VALID_SEVERITIES:
        raise ValueError(f"Invalid severity '{severity}'; allowed: {sorted(VALID_SEVERITIES)}")

    summary = str(item.get("summary") or "").strip()
    if not summary:
        raise ValueError("Review summary must be a non-empty string")

    status = str(item.get("status") or "open").strip().lower()
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{status}'; allowed: {sorted(VALID_STATUSES)}")

    rid = str(item.get("id") or fallback_id).strip()
    return {
        "id": rid,
        "target_type": target_type,
        "target_id": target_id,
        "category": category,
        "severity": severity,
        "summary": summary,
        "detail": str(item.get("detail") or "").strip(),
        "evidence_quote": str(item.get("evidence_quote") or "").strip(),
        "status": status,
        "created_by": str(item.get("created_by") or "agent").strip(),
        "updated_at": _now_iso(),
    }


def summarize_reviews(reviews: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    items = list(reviews)
    by_status = {"open": 0, "resolved": 0, "dismissed": 0}
    by_severity = {"error": 0, "warn": 0, "suggestion": 0}
    by_target: Dict[str, int] = {}
    for r in items:
        st = r.get("status", "open")
        if st in by_status:
            by_status[st] += 1
        if st == "open":
            sev = r.get("severity", "warn")
            if sev in by_severity:
                by_severity[sev] += 1
        tt = r.get("target_type", "global")
        by_target[tt] = by_target.get(tt, 0) + 1
    return {
        "total": len(items),
        "open": by_status["open"],
        "resolved": by_status["resolved"],
        "dismissed": by_status["dismissed"],
        "by_severity_open": by_severity,
        "by_target": by_target,
    }


class OverlayStore:
    """Thread-safe atomic JSON overlay store living outside target tex_root."""

    def __init__(self, path: Path):
        self.path = path.resolve()
        self._lock = threading.RLock()
        self._data: Optional[Dict[str, Any]] = None

    def _load_locked(self) -> Dict[str, Any]:
        if self._data is not None:
            return self._data
        base = empty_overlay()
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    cur = raw.get("curation")
                    if isinstance(cur, dict):
                        for k in base["curation"]:
                            if k in cur:
                                base["curation"][k] = cur[k]
                    revs = raw.get("reviews")
                    if isinstance(revs, list):
                        base["reviews"] = revs
                    if raw.get("updated_at"):
                        base["updated_at"] = str(raw["updated_at"])
            except (OSError, json.JSONDecodeError):
                pass
        self._data = base
        return self._data

    def _save_locked(self, data: Dict[str, Any]) -> None:
        data["version"] = OVERLAY_VERSION
        data["updated_at"] = _now_iso()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.parent / f".{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)
        self._data = data

    def reload(self) -> Dict[str, Any]:
        with self._lock:
            self._data = None
            return copy.deepcopy(self._load_locked())

    def get(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._load_locked())

    def get_curation(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._load_locked()["curation"])

    def get_reviews(self) -> List[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._load_locked()["reviews"])

    def update_curation(self, patch: Dict[str, Any], replace: bool = False) -> Dict[str, Any]:
        clean = validate_curation_patch(patch)
        with self._lock:
            data = copy.deepcopy(self._load_locked())
            if replace:
                data["curation"] = empty_overlay()["curation"]
            cur = data["curation"]
            for key, val in clean.items():
                if isinstance(val, dict) and isinstance(cur.get(key), dict) and not replace:
                    merged = dict(cur[key])
                    merged.update(val)
                    cur[key] = merged
                else:
                    cur[key] = val
            self._save_locked(data)
            return copy.deepcopy(data)

    def upsert_reviews(self, items: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        if not isinstance(items, list) or not items:
            raise ValueError("reviews must be a non-empty list of review objects")
        with self._lock:
            data = copy.deepcopy(self._load_locked())
            existing: List[Dict[str, Any]] = data["reviews"]
            idx_by_id = {r["id"]: i for i, r in enumerate(existing) if "id" in r}
            next_num = len(existing) + 1
            upserted: List[Dict[str, Any]] = []

            for raw in items:
                while f"rev-{next_num:03d}" in idx_by_id:
                    next_num += 1
                validated = validate_review_item(raw, fallback_id=f"rev-{next_num:03d}")
                rid = validated["id"]
                if rid in idx_by_id:
                    existing[idx_by_id[rid]] = validated
                else:
                    idx_by_id[rid] = len(existing)
                    existing.append(validated)
                    next_num += 1
                upserted.append(validated)

            self._save_locked(data)
            return copy.deepcopy(data), upserted

    def update_review_status(self, review_id: str, status: str) -> Dict[str, Any]:
        st = str(status).strip().lower()
        if st not in VALID_STATUSES:
            raise ValueError(f"Invalid status '{status}'; allowed: {sorted(VALID_STATUSES)}")
        with self._lock:
            data = copy.deepcopy(self._load_locked())
            for r in data["reviews"]:
                if r.get("id") == review_id:
                    r["status"] = st
                    r["updated_at"] = _now_iso()
                    self._save_locked(data)
                    return copy.deepcopy(r)
            raise KeyError(f"Review '{review_id}' not found")
