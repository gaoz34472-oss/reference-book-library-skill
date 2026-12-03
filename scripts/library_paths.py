"""Keep the shipped search resources separate from the user's local index."""

import os
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "references"
def resolve_index(home):
    """Resolve one complete generation, or a legacy directory without a pointer."""
    home = Path(home).resolve()
    pointer = home / 'current.json'
    if not pointer.exists():
        return home
    relative = json.loads(pointer.read_text(encoding='utf-8'))['generation']
    destination = (home / relative).resolve()
    if destination.parent != home / '.generations' or not destination.is_dir():
        raise ValueError('Invalid index generation. Restore a known complete current.json pointer.')
    return destination


HOME = Path(os.environ.get("REFERENCE_LIBRARY_HOME") or (ROOT / ".library")).expanduser().resolve()
INDEX = resolve_index(HOME)
