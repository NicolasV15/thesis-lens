#!/usr/bin/env python3
"""Read-only demo external check script for examples/demo_thesis."""
import json
import sys
from pathlib import Path


def main() -> None:
    base = Path(__file__).resolve().parent.parent / "thesis"
    tex_files = sorted(base.rglob("*.tex"))
    payload = {
        "status": "pass",
        "summary": f"Checked {len(tex_files)} TeX files in demo_thesis (read-only).",
        "checked_files": len(tex_files),
        "issues": [],
    }
    if "--json" in sys.argv:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload["summary"])


if __name__ == "__main__":
    main()
