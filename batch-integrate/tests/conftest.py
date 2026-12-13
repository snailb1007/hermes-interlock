import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
for candidate in (str(PLUGIN_DIR), str(PLUGIN_DIR / "tests")):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)
