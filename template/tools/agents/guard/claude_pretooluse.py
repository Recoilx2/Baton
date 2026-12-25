"""The hook's name before 8.96. A session opened earlier still calls it by this name, and a missing file would block
every tool call there (python exits 2): it forwards to the hook. Remove it two releases on."""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("tool_call_hook.py")), run_name="__main__")
