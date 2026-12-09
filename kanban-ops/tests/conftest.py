import importlib.util
import sys
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("kanban_ops_plugin", PLUGIN_DIR / "__init__.py")
module = importlib.util.module_from_spec(spec)
sys.modules["kanban_ops_plugin"] = module
spec.loader.exec_module(module)
