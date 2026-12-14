"""Run the misen command line from any working folder.

Root lookup: MISEN_ROOT when set, else the nearest parent folder holding plugin.json and
misen/__init__.py, else the installed package. A MISEN_ROOT that is not a plugin folder exits 2
instead of falling back, so a wrong setting never runs a different copy.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def is_plugin_root(folder):
    return (folder / "plugin.json").is_file() and (folder / "misen" / "__init__.py").is_file()


def find_root():
    env = os.environ.get("MISEN_ROOT", "").strip()
    if env:
        folder = Path(env).expanduser()
        if not is_plugin_root(folder):
            sys.stderr.write(f"misen: MISEN_ROOT={env} is not a misen plugin folder (it needs plugin.json "
                             "and misen/__init__.py). Point it at the plugin checkout or unset it.\n")
            raise SystemExit(2)
        return folder
    return next((folder for folder in HERE.parents if is_plugin_root(folder)), None)


# This file is named misen.py; keep its folder off the path so it cannot shadow the package.
sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != HERE]
root = find_root()
if root is not None:
    sys.path.insert(0, str(root))

try:
    from misen.__main__ import main
except ImportError:
    sys.stderr.write("misen: package not found. Set MISEN_ROOT to the plugin folder "
                     "(the one holding plugin.json) or run: python -m misen install --agents claude\n")
    raise SystemExit(2)

raise SystemExit(main())
