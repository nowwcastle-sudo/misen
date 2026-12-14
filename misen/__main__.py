"""Unified command line: ``python -m misen <group> <command> ...``.

Every module listed in ``REGISTRARS`` exposes ``register(cli)``. Handlers receive the parsed arguments and
return an exit code: 0 pass, 1 hard failure, 2 input error or approval required, 3 quarantined.
Commands that touch pixels set ``visual=True``; they re-exec once under ``python.visual`` from the rig when
Pillow or numpy is missing from the current interpreter.
"""
from __future__ import annotations

import argparse
import importlib
import os
import subprocess
import sys
from pathlib import Path

REGISTRARS = (
    "misen.rig",
    "misen.protocol",
    "misen.gate",
    "misen.nlm_vault",
    "misen.prose_lint",
    "misen.targets.novel",
    "misen.targets.crack",
    "misen.prompt_canon",
    "misen.studio_graph",
    "misen.visual_qa",
    "misen.stage_3d",
    "misen.colab_burst",
    "misen.installer",
    "misen.mcp_server",
)
REEXEC_FLAG = "_MISEN_VISUAL_REEXEC"
VISUAL_HINT = "Install visual extras: pip install '.[visual]' or configure python.visual in rig.json"


class Cli:
    """Argument parser registry shared by every module."""

    def __init__(self) -> None:
        from misen import __version__

        self.parser = argparse.ArgumentParser(prog="misen", description="misen studio command line")
        self.parser.add_argument("--version", action="version", version=f"misen {__version__}")
        self._top = self.parser.add_subparsers(dest="group", metavar="<group>")
        self._groups: dict[str, argparse._SubParsersAction] = {}

    def group(self, name: str, help_text: str) -> argparse._SubParsersAction:
        """Return the sub-command table of a group, creating the group on first use."""
        if name not in self._groups:
            parser = self._top.add_parser(name, help=help_text, description=help_text)
            self._groups[name] = parser.add_subparsers(dest="command", metavar="<command>")
            parser.set_defaults(func=None, group_parser=parser)
        return self._groups[name]

    def command(self, name: str, help_text: str) -> argparse.ArgumentParser:
        """Add a top-level command without sub-commands (``misen install``, ``misen submit``)."""
        return self._top.add_parser(name, help=help_text, description=help_text)


def build_cli() -> Cli:
    cli = Cli()
    for module in REGISTRARS:
        importlib.import_module(module).register(cli)
    return cli


def package_root() -> Path:
    return Path(__file__).resolve().parents[1]


def has_visual_runtime() -> bool:
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def ensure_visual_runtime(argv: list[str]) -> int | None:
    """Return None when Pillow and numpy import here, else the exit code of a one-shot re-exec."""
    if has_visual_runtime():
        return None
    if os.environ.get(REEXEC_FLAG) == "1":
        print(f"misen: visual runtime still missing after re-exec. {VISUAL_HINT}", file=sys.stderr)
        return 2
    from misen.rig import load_rig

    visual = load_rig().tool("visual_python")
    if not visual or not Path(visual).is_file():
        print(f"misen: this command needs Pillow and numpy. {VISUAL_HINT}", file=sys.stderr)
        return 2
    env = dict(os.environ, **{REEXEC_FLAG: "1", "MISEN_ROOT": str(package_root())})
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(package_root()), env.get("PYTHONPATH")]))
    return subprocess.call([visual, "-m", "misen", *argv], env=env)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    cli = build_cli()
    args = cli.parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser = getattr(args, "group_parser", cli.parser)
        parser.print_help()
        return 2
    if getattr(args, "visual", False):
        code = ensure_visual_runtime(argv)
        if code is not None:
            return code
    return int(func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
