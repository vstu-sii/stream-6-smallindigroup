"""Fixed allowlist, explicit capability and real subprocess timeout for pipeline tools."""

import json
import subprocess
import sys
from pathlib import Path

from ml.tools.evidence import CAPABILITY

ROOT = Path(__file__).resolve().parents[2]


class ToolError(RuntimeError):
    pass


def verify_evidence(text, quotes, capabilities=frozenset(), timeout=2):
    if CAPABILITY not in capabilities:
        raise PermissionError("TOOL_FORBIDDEN")
    try:
        result = subprocess.run(
            [sys.executable, "-m", "ml.tools.evidence", "--capability", CAPABILITY],
            input=json.dumps({"text": text, "quotes": quotes}, ensure_ascii=False),
            text=True,
            capture_output=True,
            timeout=timeout,
            cwd=ROOT,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        # subprocess.run kills and waits for the child before raising.
        raise ToolError("TOOL_TIMEOUT") from exc
    if result.returncode:
        raise ToolError("TOOL_INVALID_INPUT_OR_FAILURE")
    try:
        output = json.loads(result.stdout)
        if (
            set(output) != {"version", "valid", "spans"}
            or type(output["valid"]) is not bool
        ):
            raise ValueError("Bad result")
    except (ValueError, TypeError) as exc:
        raise ToolError("TOOL_INVALID_OUTPUT") from exc
    return output
