"""Read-only runner for declarative external checks in thesis-lens.yaml."""

from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime, timezone
from typing import Any, Dict, List

from .config import ExternalCheckConfig, ThesisConfig


def _infer_json_status(parsed: Any, returncode: int) -> TupleStatusSummary:
    if isinstance(parsed, dict):
        raw_status = str(parsed.get("status") or parsed.get("overall_status") or "").lower()
        if raw_status in ("pass", "passed", "ok", "success"):
            status = "pass"
        elif raw_status in ("warn", "warning"):
            status = "warn"
        elif raw_status in ("fail", "failed", "error"):
            status = "fail"
        else:
            ok_flag = parsed.get("ok")
            if isinstance(ok_flag, bool):
                status = "pass" if ok_flag else "fail"
            else:
                status = "pass" if returncode == 0 else "fail"

        summary = str(parsed.get("summary") or "")
        if not summary:
            counts = []
            for key in ("passed", "failed", "warnings", "errors", "total", "checked", "checked_files"):
                if key in parsed and isinstance(parsed[key], (int, float)):
                    counts.append(f"{key}={parsed[key]}")
            if counts:
                summary = ", ".join(counts)
            else:
                summary = f"exit={returncode}"
        return status, summary
    return ("pass" if returncode == 0 else "fail"), f"exit={returncode}"


TupleStatusSummary = tuple


def run_single_check(check: ExternalCheckConfig) -> Dict[str, Any]:
    """Execute one configured read-only CLI check with shell=False and timeout."""
    started = time.monotonic()
    ran_at = datetime.now(timezone.utc).isoformat()
    try:
        proc = subprocess.run(
            list(check.cmd),
            cwd=str(check.cwd) if check.cwd else None,
            shell=False,
            capture_output=True,
            text=True,
            timeout=check.timeout,
            check=False,
        )
        duration_ms = int((time.monotonic() - started) * 1000)
        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()

        parsed_json: Any = None
        if stdout:
            try:
                parsed_json = json.loads(stdout)
            except json.JSONDecodeError:
                parsed_json = None

        if parsed_json is not None:
            status, summary = _infer_json_status(parsed_json, proc.returncode)
        else:
            status = "pass" if proc.returncode == 0 else "fail"
            first_line = next((ln.strip() for ln in stdout.splitlines() if ln.strip()), "")
            summary = first_line[:180] if first_line else f"exit={proc.returncode}"

        return {
            "name": check.name,
            "cmd": list(check.cmd),
            "status": status,
            "returncode": proc.returncode,
            "duration_ms": duration_ms,
            "ran_at": ran_at,
            "summary": summary,
            "format": "json" if parsed_json is not None else "text",
            "json_output": parsed_json,
            "stdout": stdout,
            "stderr": stderr,
        }
    except subprocess.TimeoutExpired:
        duration_ms = int((time.monotonic() - started) * 1000)
        return {
            "name": check.name,
            "cmd": list(check.cmd),
            "status": "fail",
            "returncode": -1,
            "duration_ms": duration_ms,
            "ran_at": ran_at,
            "summary": f"Timed out after {check.timeout}s",
            "format": "text",
            "json_output": None,
            "stdout": "",
            "stderr": f"Command timed out after {check.timeout}s",
        }
    except OSError as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        return {
            "name": check.name,
            "cmd": list(check.cmd),
            "status": "fail",
            "returncode": -1,
            "duration_ms": duration_ms,
            "ran_at": ran_at,
            "summary": str(exc),
            "format": "text",
            "json_output": None,
            "stdout": "",
            "stderr": str(exc),
        }


def run_external_checks(config: ThesisConfig) -> List[Dict[str, Any]]:
    """Run all declarative external checks in sequence."""
    return [run_single_check(check) for check in config.external_checks]
