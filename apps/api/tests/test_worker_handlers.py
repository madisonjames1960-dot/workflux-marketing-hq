"""The separate worker service (`python -m app.cli ai-worker`) must know every job kind.

The web process registers handlers as a side effect of importing its routers. The separate
worker only imports app.ai.tasks, so a job kind missing there would fail in that service.
"""

import os
import subprocess
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]

CHECK = """
from app.ai import tasks  # what the worker service imports
from app.ai.jobs import HANDLERS

worker_kinds = set(HANDLERS)
import app.main  # noqa: E402  (everything the web process registers)

missing = sorted(set(HANDLERS) - worker_kinds)
print("missing:", missing)
raise SystemExit(1 if missing else 0)
"""


def test_worker_service_registers_every_job_kind():
    result = subprocess.run(  # noqa: S603  (fixed command: this Python, fixed code)
        [sys.executable, "-c", CHECK],
        cwd=API_DIR,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
