import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
for path in (str(PLUGIN_DIR), str(PLUGIN_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)
