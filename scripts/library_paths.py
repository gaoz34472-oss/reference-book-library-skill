"""Keep the shipped search resources separate from the user's local index."""

import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "references"
INDEX = Path(os.environ.get("REFERENCE_LIBRARY_HOME") or (ROOT / ".library")).expanduser().resolve()
