"""Read-only Git evolution timeline extractor for LaTeX thesis repositories."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import ThesisConfig

COMMIT_SENTINEL = "@@THESIS_LENS_COMMIT@@"
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
LATIN_RE = re.compile(r"[A-Za-z0-9]+")
FIG_BEGIN_RE = re.compile(r"\\begin\{figure\*?\}")
TAB_BEGIN_RE = re.compile(r"\\begin\{table\*?\}")
EQ_BEGIN_RE = re.compile(r"\\begin\{equation\}")


def _run_git(cwd: Path, args: List[str], timeout: int = 20) -> Optional[subprocess.CompletedProcess]:
    try:
        return subprocess.run(
            ["git", "-C", str(cwd)] + args,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _approx_line_chars(line: str) -> int:
    # Strip TeX comments & commands roughly for fast cumulative delta estimation
    clean = re.sub(r"(?<!\\)%.*", "", line)
    clean = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?", " ", clean)
    cjk = len(CJK_RE.findall(clean))
    latin = sum(len(m.group(0)) for m in LATIN_RE.finditer(clean))
    return cjk + latin


def compute_git_evolution(
    config: ThesisConfig,
    current_summary: Optional[Dict[str, Any]] = None,
    max_commits: int = 200,
) -> Dict[str, Any]:
    """Extract read-only commit history tracking chars, figures, tables, and line churn."""
    tex_root = config.tex_root.resolve()
    probe = _run_git(tex_root, ["rev-parse", "--is-inside-work-tree"])
    if probe is None or probe.returncode != 0 or probe.stdout.strip() != "true":
        return {
            "available": False,
            "reason": "Target tex_root is not a Git repository.",
            "branch": None,
            "commit_count": 0,
            "commits": [],
        }

    branch_proc = _run_git(tex_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    branch = branch_proc.stdout.strip() if branch_proc and branch_proc.returncode == 0 else "HEAD"

    # 1. Numstat pass (strictly read-only) for line churn and commit metadata
    numstat_proc = _run_git(
        tex_root,
        [
            "log",
            "--reverse",
            f"-n{max_commits}",
            "--date=iso-strict",
            f"--format={COMMIT_SENTINEL}%x1f%H%x1f%h%x1f%ad%x1f%an%x1f%s",
            "--numstat",
            "--",
            "*.tex",
            "*.bib",
        ],
    )
    if numstat_proc is None or numstat_proc.returncode != 0:
        return {
            "available": False,
            "reason": (numstat_proc.stderr.strip() if numstat_proc else "git log failed") or "No git history",
            "branch": branch,
            "commit_count": 0,
            "commits": [],
        }

    commits_by_hash: Dict[str, Dict[str, Any]] = {}
    commit_order: List[str] = []
    cur_hash: Optional[str] = None

    for line in numstat_proc.stdout.splitlines():
        if line.startswith(COMMIT_SENTINEL):
            parts = line.split("\x1f")
            if len(parts) >= 6:
                full_hash, short_hash, date_iso, author, subject = (
                    parts[1],
                    parts[2],
                    parts[3],
                    parts[4],
                    parts[5],
                )
                cur_hash = full_hash
                commit_order.append(full_hash)
                commits_by_hash[full_hash] = {
                    "hash": full_hash,
                    "short_hash": short_hash,
                    "date": date_iso,
                    "date_day": date_iso[:10],
                    "author": author,
                    "subject": subject,
                    "added_lines": 0,
                    "deleted_lines": 0,
                    "files_changed": 0,
                    "char_delta": 0,
                    "fig_delta": 0,
                    "tab_delta": 0,
                    "eq_delta": 0,
                }
            continue
        if cur_hash and "\t" in line:
            cols = line.split("\t")
            if len(cols) >= 3:
                try:
                    added = int(cols[0]) if cols[0].isdigit() else 0
                    deleted = int(cols[1]) if cols[1].isdigit() else 0
                except ValueError:
                    added, deleted = 0, 0
                rec = commits_by_hash[cur_hash]
                rec["added_lines"] += added
                rec["deleted_lines"] += deleted
                rec["files_changed"] += 1

    if not commit_order:
        return {
            "available": True,
            "reason": None,
            "branch": branch,
            "commit_count": 0,
            "commits": [],
        }

    # 2. Patch diff pass (--unified=0) for exact cumulative figure/table/char evolution
    patch_proc = _run_git(
        tex_root,
        [
            "log",
            "--reverse",
            f"-n{max_commits}",
            f"--format={COMMIT_SENTINEL}%x1f%H",
            "-p",
            "--unified=0",
            "--",
            "*.tex",
        ],
        timeout=30,
    )
    if patch_proc and patch_proc.returncode == 0:
        cur_p_hash: Optional[str] = None
        for line in patch_proc.stdout.splitlines():
            if line.startswith(COMMIT_SENTINEL):
                parts = line.split("\x1f")
                cur_p_hash = parts[1] if len(parts) >= 2 else None
                continue
            if not cur_p_hash or cur_p_hash not in commits_by_hash:
                continue
            if line.startswith("+++") or line.startswith("---"):
                continue
            if line.startswith("+"):
                body = line[1:]
                rec = commits_by_hash[cur_p_hash]
                rec["char_delta"] += _approx_line_chars(body)
                if FIG_BEGIN_RE.search(body):
                    rec["fig_delta"] += 1
                if TAB_BEGIN_RE.search(body):
                    rec["tab_delta"] += 1
                if EQ_BEGIN_RE.search(body):
                    rec["eq_delta"] += 1
            elif line.startswith("-"):
                body = line[1:]
                rec = commits_by_hash[cur_p_hash]
                rec["char_delta"] -= _approx_line_chars(body)
                if FIG_BEGIN_RE.search(body):
                    rec["fig_delta"] -= 1
                if TAB_BEGIN_RE.search(body):
                    rec["tab_delta"] -= 1
                if EQ_BEGIN_RE.search(body):
                    rec["eq_delta"] -= 1

    # Accumulate series forward and anchor final scale cleanly if HEAD summary is provided
    timeline: List[Dict[str, Any]] = []
    cum_chars = 0
    cum_figs = 0
    cum_tabs = 0
    cum_eqs = 0
    cum_lines = 0

    for h in commit_order:
        rec = commits_by_hash[h]
        cum_chars = max(0, cum_chars + rec["char_delta"])
        cum_figs = max(0, cum_figs + rec["fig_delta"])
        cum_tabs = max(0, cum_tabs + rec["tab_delta"])
        cum_eqs = max(0, cum_eqs + rec["eq_delta"])
        cum_lines = max(0, cum_lines + rec["added_lines"] - rec["deleted_lines"])
        timeline.append(
            {
                "hash": rec["hash"],
                "short_hash": rec["short_hash"],
                "date": rec["date"],
                "date_day": rec["date_day"],
                "author": rec["author"],
                "subject": rec["subject"],
                "added_lines": rec["added_lines"],
                "deleted_lines": rec["deleted_lines"],
                "files_changed": rec["files_changed"],
                "estimated_chars": cum_chars,
                "figure_count": cum_figs,
                "table_count": cum_tabs,
                "equation_count": cum_eqs,
                "net_lines": cum_lines,
            }
        )

    # Calibrate estimated_chars proportionally to current parsed total_chars when available
    if current_summary and timeline and timeline[-1]["estimated_chars"] > 0:
        head_chars = int(current_summary.get("total_chars") or 0)
        if head_chars > 0:
            scale = head_chars / timeline[-1]["estimated_chars"]
            for pt in timeline:
                pt["estimated_chars"] = int(round(pt["estimated_chars"] * scale))

    return {
        "available": True,
        "reason": None,
        "branch": branch,
        "commit_count": len(timeline),
        "first_date": timeline[0]["date_day"],
        "last_date": timeline[-1]["date_day"],
        "commits": timeline,
    }
