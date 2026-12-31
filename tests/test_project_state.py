"""Tests for lightweight local project state (.misen.json / state.json), release CLI, and path/identifier security."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from tests.base import MisenTestCase

from misen import core_io, project_state, rig as rigmod

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
WEBP_BYTES = b"RIFF\x1c\x00\x00\x00WEBPVP8L" + b"\x00" * 16


def write_json(path: Path, value: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


class ProjectStateTests(MisenTestCase):
    def _stage_dual_project(self) -> tuple[Path, dict]:
        example = copy.deepcopy(rigmod.read_resource_json("profiles", "examples", "two_scene_dual_example.json"))
        proj = self.tmp / "work"
        project_state.init_project(proj, "lighthouse-logbook", mode="dual", genre_profile="thriller")
        write_json(proj / "scene_cards.json", example["scene_cards"])
        write_json(proj / "crack_package.json", example["crack_package"])
        for loc, layout in example["stage"].items():
            write_json(proj / "stage" / loc / "layout.json", layout)
        from misen.targets import novel

        bodies = novel.split_manuscript(example["novel_excerpt"])
        (proj / "scenes").mkdir(exist_ok=True)
        for sid, body in bodies.items():
            (proj / "scenes" / f"{sid}.md").write_text(body, encoding="utf-8")
        (proj / "media").mkdir(exist_ok=True)
        (proj / "media" / "mujin_rope.webp").write_bytes(WEBP_BYTES)
        (proj / "media" / "lamp_room_midnight.png").write_bytes(PNG_BYTES)
        return proj, example

    def test_init_load_approve_status_and_approved_objects(self) -> None:
        proj = self.tmp / "proj"
        meta = project_state.init_project(proj, "alpha_work", mode="dual", template_id="ANIMA_BASE")
        self.assertEqual(meta["schema"], project_state.PROJECT_SCHEMA)
        self.assertEqual(meta["work_slug"], "alpha_work")
        self.assertEqual(project_state.load_project(proj)["work_slug"], "alpha_work")

        prose_file = proj / "beats" / "S01.md"
        prose_file.parent.mkdir(parents=True, exist_ok=True)
        prose_file.write_text("비 오는 부두에 등불이 켜졌다.\n", encoding="utf-8")
        draft_file = proj / "beats" / "S02_draft.md"
        draft_file.write_text("초안 문장이다.\n", encoding="utf-8")
        visual_file = proj / "assets" / "cover.webp"
        visual_file.parent.mkdir(parents=True, exist_ok=True)
        visual_file.write_bytes(WEBP_BYTES)

        rec_prose = project_state.approve_beat(proj, "S01", "prose", Path("beats/S01.md"))
        self.assertEqual((rec_prose["beat_id"], rec_prose["kind"], rec_prose["status"]), ("S01", "prose", "approved"))
        self.assertEqual(rec_prose["path"], "beats/S01.md")
        self.assertEqual(rec_prose["sha256"], core_io.sha256_file(prose_file))

        project_state.approve_beat(proj, "S02", "prose", draft_file, status="draft")
        project_state.approve_beat(proj, "cover", "visual", visual_file)

        status = project_state.project_status(proj)
        self.assertTrue(status["ok"])
        self.assertEqual(status["counts"], {"total": 3, "approved": 2, "draft": 1, "prose": 2, "visual": 1})

        objs = project_state.approved_objects(proj)
        self.assertEqual(
            objs,
            [
                {"beat_id": "S01", "kind": "prose", "object_path": "beats/S01.md", "sha256": core_io.sha256_file(prose_file)},
                {"beat_id": "cover", "kind": "visual", "object_path": "assets/cover.webp", "sha256": core_io.sha256_file(visual_file)},
            ],
        )

    def test_cli_project_lifecycle_and_release_novel_and_crack(self) -> None:
        proj, example = self._stage_dual_project()
        cli_proj = self.tmp / "cli_proj"
        code, init_rep = self.run_cli_json(
            "project", "init", "--project", str(cli_proj), "--slug", "cli-work", "--mode", "dual"
        )
        self.assertEqual(code, 0, init_rep)
        self.assertEqual(init_rep["project"]["work_slug"], "cli-work")

        for sid in ("S01", "S02"):
            code, app_rep = self.run_cli_json(
                "project", "approve", "--project", str(proj), "--beat", sid,
                "--kind", "prose", "--file", f"scenes/{sid}.md",
            )
            self.assertEqual(code, 0, app_rep)
        for aid, fname in (("mujin_rope", "mujin_rope.webp"), ("lamp_room_midnight", "lamp_room_midnight.png")):
            code, app_rep = self.run_cli_json(
                "project", "approve", "--project", str(proj), "--beat", aid,
                "--kind", "visual", "--file", f"media/{fname}",
            )
            self.assertEqual(code, 0, app_rep)

        code, status_rep = self.run_cli_json("project", "status", "--project", str(proj))
        self.assertEqual(code, 0, status_rep)
        self.assertEqual(status_rep["counts"]["approved"], 4)

        novel_out = self.tmp / "rel_novel"
        code, novel_rep = self.run_cli_json("release", "--project", str(proj), "--target", "novel", "--out", str(novel_out))
        self.assertEqual(code, 0, novel_rep)
        self.assertTrue((novel_out / "novel.md").is_file())

        crack_out = self.tmp / "rel_crack"
        code, crack_rep = self.run_cli_json("release", "--project", str(proj), "--target", "crack", "--out", str(crack_out))
        self.assertEqual(code, 0, crack_rep)
        self.assertEqual(json.loads((crack_out / "work_spec.json").read_text(encoding="utf-8")), example["work_spec"])


class ProjectStateSecurityTests(MisenTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.proj = self.tmp / "sec_proj"
        project_state.init_project(self.proj, "sec-work")
        (self.proj / "inside.md").write_text("안전한 내부 원고\n", encoding="utf-8")
        (self.tmp / "outside.md").write_text("외부 기밀\n", encoding="utf-8")

    def test_rejects_invalid_work_slug_and_beat_id(self) -> None:
        for bad_slug in ("", " ", "../escape", "a/b", "a\\b", "slug with spaces", "한글", "a.b", "a\x00b"):
            with self.subTest(work_slug=bad_slug):
                with self.assertRaises(ValueError):
                    project_state.init_project(self.tmp / "bad_init", bad_slug)
                code, _, _ = self.run_cli("project", "init", "--project", str(self.tmp / "bad_cli"), "--slug", bad_slug)
                self.assertEqual(code, 2)

        for bad_beat in ("", " ", "../S01", "a/b", "a\\b", "S01.md", "beat 1", "S01\x00"):
            with self.subTest(beat_id=bad_beat):
                with self.assertRaises(ValueError):
                    project_state.approve_beat(self.proj, bad_beat, "prose", "inside.md")
                code, _, _ = self.run_cli(
                    "project", "approve", "--project", str(self.proj),
                    "--beat", bad_beat, "--kind", "prose", "--file", "inside.md",
                )
                self.assertEqual(code, 2)

    def test_rejects_traversal_outside_absolute_anchors_and_nul_bytes(self) -> None:
        outside_abs = str((self.tmp / "outside.md").resolve())
        for bad_path in (
            "../outside.md",
            "sub/../../outside.md",
            outside_abs,
            "/etc/passwd",
            "\\Windows\\System32\\drivers\\etc\\hosts",
            "C:outside.md",
            "C" + ":\\outside.md",
            "\\\\127.0.0.1\\share\\secret.md",
            "inside.md\x00.txt",
        ):
            with self.subTest(path=bad_path):
                with self.assertRaises(ValueError):
                    project_state.approve_beat(self.proj, "S01", "prose", bad_path)

    def test_safe_resolve_under_blocks_all_dangerous_paths_and_escaping_symlinks(self) -> None:
        base = self.proj.resolve()
        self.assertEqual(core_io.safe_resolve_under(base, "inside.md"), (base / "inside.md").resolve())

        for bad in ("../outside.md", "/abs/path", "\\rooted\\path", "D:rel.txt", "D" + ":\\abs.txt",
                    "\\\\127.0.0.1\\share\\file.txt", "a\x00b", "   "):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    core_io.safe_resolve_under(base, bad)

        outside = self.tmp / "outside.md"
        link_path = self.proj / "escape_link.md"
        try:
            os.symlink(outside, link_path)
            symlink_created = True
        except (OSError, NotImplementedError):
            symlink_created = False

        if symlink_created:
            with self.assertRaisesRegex(ValueError, "symlink|escapes"):
                core_io.safe_resolve_under(base, "escape_link.md")
            with self.assertRaisesRegex(ValueError, "symlink|escapes"):
                project_state.approve_beat(self.proj, "S01", "prose", "escape_link.md")

        # Always verify intermediate/target symlink escape detection deterministically without skipping.
        orig_is_symlink = Path.is_symlink
        orig_resolve = Path.resolve

        def fake_is_symlink(path_obj: Path) -> bool:
            if path_obj.name == "sym_dir":
                return True
            return orig_is_symlink(path_obj)

        def fake_resolve(path_obj: Path, strict: bool = False) -> Path:
            if path_obj.name == "sym_dir":
                return self.tmp.resolve()
            return orig_resolve(path_obj, strict=strict)

        with mock.patch.object(Path, "is_symlink", fake_is_symlink), mock.patch.object(Path, "resolve", fake_resolve):
            with self.assertRaisesRegex(ValueError, "symlink escapes"):
                core_io.safe_resolve_under(base, "sym_dir/outside.md")

    def test_tampered_state_path_rejected_by_approved_objects(self) -> None:
        project_state.approve_beat(self.proj, "S01", "prose", "inside.md")
        state_path = self.proj / project_state.STATE_FILE
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["beats"]["S01"]["path"] = "../outside.md"
        state_path.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaises(ValueError):
            project_state.approved_objects(self.proj)

    def test_project_state_and_safe_resolve_under_work_under_junction_or_symlink(self) -> None:
        real_root = self.tmp / "real_mount"
        real_root.mkdir()
        link_root = self.tmp / "link_mount"
        created = False
        if os.name == "nt":
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_root), str(real_root)],
                capture_output=True, text=True,
            )
            created = proc.returncode == 0
        if not created:
            try:
                os.symlink(real_root, link_root, target_is_directory=True)
                created = True
            except (OSError, NotImplementedError):
                created = False
        if created:
            self.addCleanup(lambda: os.rmdir(link_root) if os.name == "nt" and link_root.exists() else link_root.unlink(missing_ok=True))

        mounted_proj = (link_root if created else real_root) / "junc_proj"
        project_state.init_project(mounted_proj, "junction-work")
        beat_file = mounted_proj / "scenes" / "S01.md"
        beat_file.parent.mkdir(parents=True, exist_ok=True)
        beat_file.write_text("정션 아래 프로젝트 원고.\n", encoding="utf-8")

        resolved = core_io.safe_resolve_under(mounted_proj, "scenes/S01.md")
        self.assertEqual(resolved, beat_file.resolve())
        rec = project_state.approve_beat(mounted_proj, "S01", "prose", "scenes/S01.md")
        self.assertEqual(rec["status"], "approved")
        self.assertEqual(len(project_state.approved_objects(mounted_proj)), 1)
        with self.assertRaises(ValueError):
            core_io.safe_resolve_under(mounted_proj, "../outside.md")


if __name__ == "__main__":
    unittest.main()
