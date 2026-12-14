"""Hermetic test base: every test runs with ``MISEN_HOME`` pointing at an empty temporary folder."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def has_visual_runtime() -> bool:
    try:
        import numpy  # noqa: F401
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


requires_visual = unittest.skipUnless(has_visual_runtime(), "visual extras (Pillow, numpy) not installed")


class MisenTestCase(unittest.TestCase):
    """Isolates Ring 1: ``MISEN_HOME`` is an empty temp folder and tool overrides are cleared."""

    ISOLATED_ENV = ("MISEN_HOME", "MISEN_VISUAL_PYTHON", "ANGELO_EXE", "BLENDER_EXE", "NLM_EXE",
                    "MISEN_CLAUDE_EXE", "MISEN_CODEX_EXE", "BLENDER_USER_RESOURCES", "_MISEN_VISUAL_REEXEC")

    def setUp(self) -> None:
        super().setUp()
        self._saved_env = {key: os.environ.get(key) for key in self.ISOLATED_ENV}
        for key in self.ISOLATED_ENV:
            os.environ.pop(key, None)
        self.tmp = Path(tempfile.mkdtemp(prefix="misen_test_"))
        self.misen_home = self.tmp / "misen_home"
        self.misen_home.mkdir()
        os.environ["MISEN_HOME"] = str(self.misen_home)
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.tmp, ignore_errors=True)

    def use_rig_fixture(self, name: str = "rig_sample") -> Path:
        """Copy a synthetic Ring 1 fixture into the isolated home and return its path."""
        target = self.tmp / name
        shutil.copytree(FIXTURES / name, target)
        os.environ["MISEN_HOME"] = str(target)
        return target

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        """Run ``misen`` in-process and return (exit code, stdout, stderr)."""
        from misen.__main__ import main

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(list(argv))
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 2
        return code, out.getvalue(), err.getvalue()

    def run_cli_json(self, *argv: str) -> tuple[int, object]:
        code, out, err = self.run_cli(*argv)
        try:
            return code, json.loads(out)
        except ValueError as exc:
            raise AssertionError(f"stdout is not JSON (exit {code}):\n{out}\n{err}") from exc
