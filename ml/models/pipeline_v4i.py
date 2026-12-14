"""Selected candidate: F model requests, H explicit host metadata policy."""

import hashlib
from pathlib import Path
from ml.models.pipeline_v4f import requests  # noqa: F401
from ml.models.pipeline_v4h import convert  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
PATHS = [
    Path(__file__),
    ROOT / "ml/models/pipeline_v4.py",
    ROOT / "ml/models/pipeline_v4f.py",
    ROOT / "ml/models/pipeline_v4h.py",
    ROOT / "ml/tools/source.py",
    ROOT / "ml/tools/evidence.py",
    ROOT / "ml/tools/client.py",
    ROOT / "ml/prompts_v2/f-safety-triage.txt",
    ROOT / "ml/prompts_v2/f-ordinary.txt",
]
PROMPT_VERSION = (
    "lab4-validated-policy@"
    + hashlib.sha256(b"".join(p.read_bytes() for p in PATHS)).hexdigest()[:16]
)
