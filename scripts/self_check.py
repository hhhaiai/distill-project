#!/usr/bin/env python3
"""Cross-platform self-check for Linux/macOS commercial baseline."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd: list[str], **kwargs):
    print("$", " ".join(cmd))
    return subprocess.run(cmd, cwd=ROOT, text=True, check=True, **kwargs)


def main() -> int:
    run([sys.executable, "-m", "py_compile", "scripts/distill.py", "scripts/web.py", "protocol/protocol_gen.py"])
    run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"])
    with tempfile.TemporaryDirectory() as tmp:
        run([
            sys.executable,
            "scripts/distill.py",
            "--name",
            "Smoke",
            "--slug",
            "smoke-person",
            "--role",
            "colleague",
            "--mode",
            "hybrid",
            "--text",
            "Smoke: first write an RFC, then verify with logs.",
            "--output-base",
            tmp,
            "--dry-run",
        ])
        manifest_path = Path(tmp) / "smoke-person" / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["schema"] == "distill-project/2.0"
        assert manifest["dry_run"] is True
        assert (Path(tmp) / "smoke-person" / "SKILL.md").is_file()
    print("✅ self-check passed on", sys.platform)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
