"""Canon Vault, NotebookLM sync, headless 3D stage orchestration and Colab burst gates.

Every input is synthetic and generated here. Nothing starts Angelo, Blender, nlm or a Colab VM.
"""
from __future__ import annotations

import contextlib
import importlib
import inspect
import json
import os
import re
import struct
import subprocess
import sys
import unicodedata
import unittest
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.base import MisenTestCase

from misen import colab_burst as colab
from misen import nlm_vault as nlm
from misen import stage_3d as stage


def write_png(path: Path, width: int, height: int, value: int = 90) -> Path:
    """A real RGB PNG written with the standard library."""
    path.parent.mkdir(parents=True, exist_ok=True)
    row = b"\x00" + bytes([value]) * (width * 3)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))
    return path


def win_path(drive: str, *parts: str) -> str:
    return drive + ":/" + "/".join(parts)


def set_rig_keys(rig_home: Path, **sections) -> None:
    rig_file = rig_home / "rig.json"
    data = json.loads(rig_file.read_text(encoding="utf-8"))
    for key, value in sections.items():
        data[key] = {**data.get(key, {}), **value}
    rig_file.write_text(json.dumps(data), encoding="utf-8")


class StageSpecFixture:
    def stage_spec(self, root: Path, **changes) -> tuple[Path, dict]:
        (root / "desk.obj").write_text("o desk\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
        spec = {"location_id": "loc_invented", "layout_rev": 2,
                "room": {"width": 4, "depth": 3, "height": 2.6, "wall": {"color": "#d9cdb8"}},
                "props": [{"object_id": "loc_desk_A", "semantic_class": "desk", "color": "#6b4a2f",
                           "location": [0, 1, 0], "dimensions": [1.2, 0.6, 0.75]},
                          {"object_id": "loc_hero", "semantic_class": "hero_prop", "asset": "desk.obj",
                           "license_info": {"license": "CC0"}}],
                "cameras": [{"camera_id": "cam_w", "resolution": [1536, 1024], "lens_mm": 35,
                             "location": [0, -3, 1.4], "rotation_euler": [85, 0, 0]},
                            {"camera_id": "cam_p", "resolution": [1440, 2160], "lens_mm": 50,
                             "location": [1, -2, 1.5], "rotation_euler": [80, 0, 20]}]}
        spec.update(changes)
        path = root / "stage_spec.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        return path, spec


class StageSpecAndLayoutTests(StageSpecFixture, MisenTestCase):
    def test_spec_validation_shift_default_and_id_colors(self):
        _, spec = self.stage_spec(self.tmp)
        self.assertEqual(stage.validate_stage_spec(spec), ([], []))
        clay = json.loads(json.dumps(spec))
        clay["props"].append({"object_id": "loc_desk_A", "semantic_class": "box", "color": "#ffffff"})
        clay["props"].append({"object_id": "loc_clay_box", "semantic_class": "box"})
        errors, _ = stage.validate_stage_spec(clay)
        self.assertTrue(any("duplicated" in e for e in errors))
        self.assertTrue(any("no gray clay" in e for e in errors))
        odd = json.loads(json.dumps(spec))
        odd["cameras"][0]["resolution"] = [800, 600]
        self.assertTrue(stage.validate_stage_spec(odd)[1])
        self.assertTrue(stage.validate_stage_spec(odd, strict_resolution=True)[0])
        self.assertEqual(stage.default_shift_x((2304, 1536), True), 0.085)
        self.assertEqual(stage.default_shift_x((1440, 2160), True), 0.0)
        self.assertEqual(stage.default_shift_x((1536, 1024), False), 0.0)
        colors = {stage.id_color_for_index(i) for i in range(1, 201)}
        self.assertEqual(len(colors), 200)
        self.assertNotIn((0, 0, 0), colors)

    def test_relative_anchor_resolves_from_cwd_then_spec_folder(self):
        root = self.tmp / "work"
        loc = root / "stage" / "loc01"
        loc.mkdir(parents=True)
        self.stage_spec(loc)
        write_png(loc / "anchor_wide.png", 48, 32)
        argv = ["scene", "stage", "--stage-spec", "stage/loc01/stage_spec.json", "--out", "stage/loc01/render",
                "--anchor-camera", "cam_w", "--engine", "fake-engine", "--dry-run", "--anchor-2d-projection"]
        with contextlib.chdir(root):
            for anchor in ("stage/loc01/anchor_wide.png", "anchor_wide.png"):
                code, res = self.run_cli_json(*argv, anchor)
                self.assertEqual(code, 0, (anchor, res))
                self.assertEqual(Path(res["job"]["anchor_projection"]["image"]), (loc / "anchor_wide.png").resolve())
            code, res = self.run_cli_json(*argv, "stage/loc01/missing.png")
            self.assertEqual(code, 2)
            message = res["errors"][0]
            self.assertIn("not found; tried", message)
            tried = message.split("tried ", 1)[1].split(", ")
            self.assertEqual(Path(tried[0]).resolve(), (root / "stage/loc01/missing.png").resolve())
            self.assertEqual(Path(tried[1]).resolve(), (loc / "stage/loc01/missing.png").resolve())
        write_png(root / "anchor_wide.png", 48, 32)
        self.assertEqual(stage.resolve_anchor_path("anchor_wide.png", loc, cwd=root), (root / "anchor_wide.png").resolve())
        self.assertEqual(stage.resolve_anchor_path("anchor_wide.png", loc, cwd=root / "stage"),
                         (loc / "anchor_wide.png").resolve())

    def test_anchor_aspect_must_match_its_camera(self):
        spec_path, _ = self.stage_spec(self.tmp)
        write_png(self.tmp / "square.png", 32, 32)
        with self.assertRaisesRegex(stage.StageSpecError, "aspect"):
            stage.run_stage_build(spec_path, self.tmp / "out", engine_exe="fake-engine", dry_run=True,
                                  anchor_2d_projection=self.tmp / "square.png", anchor_camera="cam_w")

    def test_help_states_the_measured_safe_zone_shift_and_anchor_lookup(self):
        code, out, _ = self.run_cli("scene", "stage", "--help")
        self.assertEqual(code, 0)
        text = " ".join(out.split())
        self.assertIn("+0.085", text)
        self.assertNotIn("-0.085", text)
        self.assertIn("current folder first", text)

    def test_dry_run_command_job_and_no_side_effects(self):
        spec_path, _ = self.stage_spec(self.tmp)
        os_env = {"ANGELO_EXE": "angelo-fake"}
        with mock.patch.dict("os.environ", os_env):
            res = stage.run_stage_build(spec_path, self.tmp / "out", dry_run=True)
        self.assertEqual(res["command"][0], "angelo-fake")
        self.assertEqual(res["command"][1:6], ["-b", "--factory-startup", "--python-exit-code", "1", "--python"])
        self.assertEqual(Path(res["command"][6]).name, "blender_5pass_worker.py")
        self.assertEqual(res["command"][-2], "--")
        self.assertEqual((res["engine"], res["engine_source"]), ("angelo", "env:ANGELO_EXE"))
        cams = {c["camera_id"]: c for c in res["job"]["cameras"]}
        self.assertEqual(cams["cam_w"]["shift_x"], 0.085)
        self.assertEqual(cams["cam_p"]["shift_x"], 0.0)
        self.assertEqual([p["pass_index"] for p in res["job"]["props"]], [1, 2])
        self.assertFalse((self.tmp / "out").exists())


class AssetGateTests(StageSpecFixture, MisenTestCase):
    def test_hash_and_rights_under_an_operator_policy(self):
        self.use_rig_fixture()
        _, spec = self.stage_spec(self.tmp)
        ok = stage.asset_license_gate(spec, base_dir=self.tmp, release_track="track_b_original_unreleased")
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(ok["assets"][0]["sha256"], stage.sha256_file(self.tmp / "desk.obj"))
        wrong = json.loads(json.dumps(spec))
        wrong["props"][1]["license_info"]["sha256"] = "0" * 64
        self.assertIn("sha256 mismatch for desk.obj", stage.asset_license_gate(wrong, base_dir=self.tmp)["errors"])
        nc = json.loads(json.dumps(spec))
        nc["props"][1]["license_info"] = {"license": "CC-BY-NC-4.0"}
        track_a = stage.asset_license_gate(nc, base_dir=self.tmp)
        self.assertTrue(track_a["ok"])
        self.assertTrue(track_a["warnings"])
        self.assertFalse(stage.asset_license_gate(nc, base_dir=self.tmp, release_track="external_novel_webtoon")["ok"])
        unrecorded = json.loads(json.dumps(spec))
        unrecorded["props"][1]["license_info"] = {}
        for track in stage.RELEASE_TRACKS:
            res = stage.asset_license_gate(unrecorded, base_dir=self.tmp, release_track=track)
            self.assertTrue(res["ok"], (track, res))
            self.assertEqual(len(res["unrecorded_allowed_assets"]), 1)

    def test_ring0_default_policy_blocks_unrecorded_assets(self):
        _, spec = self.stage_spec(self.tmp)
        spec["props"][1]["license_info"] = {}
        self.assertFalse(stage.asset_license_gate(spec, base_dir=self.tmp)["ok"])

    def test_hunyuan3d_is_blocked_on_every_path(self):
        from misen.prompt_canon import KR_EXCLUSION_MESSAGE

        self.use_rig_fixture()
        _, spec = self.stage_spec(self.tmp)
        kr = json.loads(json.dumps(spec))
        kr["props"][1]["license_info"] = {"license": "CC0", "generator": "Hunyuan3D-2.1"}
        with self.assertRaises(PermissionError) as caught:
            stage.asset_license_gate(kr, base_dir=self.tmp)
        self.assertEqual(str(caught.exception), KR_EXCLUSION_MESSAGE)
        (self.tmp / "desk.glb").write_bytes(b"glTF-invented")
        one = {"location_id": "loc_x", "props": [{"object_id": "d", "semantic_class": "desk", "asset": "desk.glb"}],
               "cameras": [{"camera_id": "c", "resolution": [1536, 1024], "location": [0, -3, 1],
                            "rotation_euler": [90, 0, 0]}]}
        record = [{"asset_id": "desk_mesh", "path": "desk.glb", "generator": "Hunyuan3D-2.1", "license": "CC0"}]
        with self.assertRaises(PermissionError):
            stage.asset_license_gate(one, base_dir=self.tmp, extra_assets=record)
        with self.assertRaises(PermissionError):
            stage.asset_license_gate({**one, "assets": [{"asset_id": "desk_mesh", "notes": "hunyuan3d 2mv"}]},
                                     base_dir=self.tmp)
        keyed = {**one, "props": [{**one["props"][0], "asset_id": "desk_mesh"}],
                 "assets": [{"asset_id": "desk_mesh", "license": "CC-BY-NC-4.0"}]}
        self.assertFalse(stage.asset_license_gate(keyed, base_dir=self.tmp,
                                                  release_track="track_b_original_unreleased")["ok"])
        spec_path, _ = self.stage_spec(self.tmp, props=[{"object_id": "p", "semantic_class": "prop",
                                                         "asset": "hunyuan3d_2_1_desk.glb"}])
        code, res = self.run_cli_json("scene", "stage", "--stage-spec", str(spec_path), "--out",
                                      str(self.tmp / "o"), "--engine", "fake-engine", "--dry-run")
        self.assertEqual(code, 1)
        self.assertTrue(res["permission_denied"])


class EngineDiscoveryTests(MisenTestCase):
    def test_discovery_order_angelo_then_blender_with_env_overrides(self):
        rig_home = self.use_rig_fixture()
        from misen.rig import load_rig

        def resolve(env: dict, which=None):
            with mock.patch.dict("os.environ", env), mock.patch.object(stage.shutil, "which", return_value=which):
                return stage.resolve_engine(None, load_rig())

        self.assertEqual(resolve({}), (None, "none"))
        self.assertEqual(resolve({}, which="blender-on-path"), ("blender-on-path", "path"))
        set_rig_keys(rig_home, angelo={"blender_fallback_exe": "rig-blender"})
        self.assertEqual(resolve({}, which="blender-on-path"), ("rig-blender", "rig:angelo.blender_fallback_exe"))
        self.assertEqual(resolve({"BLENDER_EXE": "env-blender"}), ("env-blender", "env:BLENDER_EXE"))
        set_rig_keys(rig_home, angelo={"exe": "rig-Angelo.exe"})
        self.assertEqual(resolve({"BLENDER_EXE": "env-blender"}), ("rig-Angelo.exe", "rig:angelo.exe"))
        self.assertEqual(resolve({"BLENDER_EXE": "env-blender", "ANGELO_EXE": "env-Angelo.exe"}),
                         ("env-Angelo.exe", "env:ANGELO_EXE"))
        self.assertEqual(stage.resolve_engine("cli-engine", load_rig()), ("cli-engine", "cli"))
        self.assertEqual(stage.engine_kind("rig-Angelo.exe"), "blender")
        self.assertEqual(stage.engine_kind("tools/Angelo.exe"), "angelo")
        self.assertEqual(stage.engine_kind("blender"), "blender")

    def test_no_engine_fails_a_real_run_but_not_a_dry_run(self):
        spec_path, _ = StageSpecFixture().stage_spec(self.tmp)
        with mock.patch.object(stage.shutil, "which", return_value=None):
            dry = stage.run_stage_build(spec_path, self.tmp / "out", dry_run=True)
            self.assertTrue(dry["ok"])
            self.assertEqual(dry["command"][0], "blender")
            self.assertTrue(any("no Angelo or Blender" in w for w in dry["warnings"]))
            code, res = self.run_cli_json("scene", "stage", "--stage-spec", str(spec_path), "--out",
                                          str(self.tmp / "out"))
        self.assertEqual(code, 2)
        self.assertIn("ANGELO_EXE", res["errors"][0])

    def test_user_resources_guard_keeps_the_c_drive_clean(self):
        rig_home = self.use_rig_fixture()
        from misen.rig import load_rig

        angelo_res, blender_res = win_path("E", "angelo-res"), win_path("E", "blender-res")
        set_rig_keys(rig_home, angelo={"user_resources": angelo_res, "blender_user_resources": blender_res})
        rig = load_rig()
        env = stage.engine_environment("x/Angelo.exe", rig, {}, platform="win32")
        self.assertEqual(env["overrides"], {"BLENDER_USER_RESOURCES": angelo_res})
        self.assertEqual(env["user_resources_source"], "rig:angelo.user_resources")
        env = stage.engine_environment("x/blender.exe", rig, {}, platform="win32")
        self.assertEqual(env["overrides"], {"BLENDER_USER_RESOURCES": blender_res})
        self.assertEqual(stage.engine_environment("x/Angelo.exe", rig, {}, platform="linux")["overrides"], {})
        explicit_c = win_path("C", "chosen-by-caller")
        env = stage.engine_environment("x/Angelo.exe", rig, {"BLENDER_USER_RESOURCES": explicit_c}, platform="win32")
        self.assertEqual((env["overrides"], env["user_resources_source"]), ({}, "env:BLENDER_USER_RESOURCES"))
        set_rig_keys(rig_home, angelo={"user_resources": win_path("c", "Users", "someone", "res")})
        with self.assertRaisesRegex(stage.EngineConfigError, "C drive"):
            stage.engine_environment("x/Angelo.exe", load_rig(), {}, platform="win32")
        set_rig_keys(rig_home, angelo={"user_resources": None})
        env = stage.engine_environment("x/Angelo.exe", load_rig(), {}, platform="win32")
        self.assertEqual(env["overrides"], {})
        self.assertTrue(env["warnings"])

    def test_c_drive_refusal_reaches_the_cli_on_windows(self):
        rig_home = self.use_rig_fixture()
        set_rig_keys(rig_home, angelo={"exe": "tools/Angelo.exe", "user_resources": win_path("C", "res")})
        spec_path, _ = StageSpecFixture().stage_spec(self.tmp)
        # Only stage_3d sees Windows; the real sys stays intact so shutil.which keeps its host behaviour.
        with mock.patch.object(stage, "sys", SimpleNamespace(platform="win32")):
            code, res = self.run_cli_json("scene", "stage", "--stage-spec", str(spec_path), "--out",
                                          str(self.tmp / "out"), "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("C drive", res["errors"][0])


class WorkerPackagingTests(MisenTestCase):
    def test_worker_is_package_data_and_never_imported(self):
        from misen.__main__ import build_cli
        from misen.rig import resource

        worker = resource("workers", stage.WORKER_FILE)
        self.assertTrue(worker.is_file())
        source = worker.read_text(encoding="utf-8")
        compile(source, stage.WORKER_FILE, "exec")
        self.assertIn("import bpy", source)
        self.assertNotRegex(source, r"(?m)^\s*(?:from|import)\s+misen\b")
        self.assertEqual(stage.worker_source(), worker.read_bytes())
        sys.modules.pop("misen.workers.blender_5pass_worker", None)
        build_cli()
        self.assertNotIn("misen.workers.blender_5pass_worker", sys.modules)
        with self.assertRaises(ImportError):
            importlib.import_module("misen.workers.blender_5pass_worker")
        sys.modules.pop("misen.workers.blender_5pass_worker", None)


class ManifestSignerTests(StageSpecFixture, MisenTestCase):
    def _fake_engine(self, behaviour: dict, *, real_pid: bool = True):
        def run(command, timeout_s):
            job = json.loads(Path(command[-1]).read_text(encoding="utf-8"))
            behaviour["worker_bytes"] = Path(command[6]).read_bytes()
            out = Path(job["out_dir"])
            for cam in job["cameras"]:
                w, h = cam["resolution"]
                for name in stage.PASS_FILES:
                    write_png(out / cam["camera_id"] / name, w, h)
                (out / cam["camera_id"] / "object_id_legend.json").write_text("{}", encoding="utf-8")
            (out / "layout.json").write_text(json.dumps({"location_id": job["location_id"]}), encoding="utf-8")
            (out / "stage.blend").write_bytes(b"BLEND-invented")
            report = {"ok": True, "blender_version": "5.3.0",
                      "run_id": job["run_id"] if behaviour["echo_run_id"] else "stale-run",
                      "cameras": {c["camera_id"]: {"id_unmatched_pixels": behaviour["unmatched"]}
                                  for c in job["cameras"]}}
            (out / "worker_report.json").write_text(json.dumps(report), encoding="utf-8")
            if real_pid:
                finished = subprocess.Popen([sys.executable, "-c", "pass"])
                finished.wait()
                pid = finished.pid
            else:
                pid = 999_999_999
            return {"returncode": 0, "pid": pid, "timed_out": False}
        return run

    def test_post_render_manifest_binding_and_tamper_detection(self):
        self.use_rig_fixture()
        behaviour = {"unmatched": 0, "echo_run_id": True}
        spec_path, _ = self.stage_spec(self.tmp, cameras=[{"camera_id": "cam_s", "resolution": [24, 16], "lens_mm": 35,
                                                           "location": [0, -3, 1.4], "rotation_euler": [85, 0, 0]}])
        res = stage.run_stage_build(spec_path, self.tmp / "out", engine_exe="fake-engine",
                                    runner=self._fake_engine(behaviour))
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["blender_exit_verified"])
        self.assertEqual(behaviour["worker_bytes"], stage.worker_source())
        manifest_path = Path(res["cameras"]["cam_s"]["manifest"])
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key in (*stage.PASS_KEYS, "layout_sha256", "camera_id", "resolution", "binding_sha256"):
            self.assertIn(key, manifest)
        self.assertEqual(manifest["schema"], stage.MANIFEST_SCHEMA)
        self.assertEqual(manifest["binding_sha256"], stage.manifest_binding_digest(manifest))
        self.assertIs(manifest["blender_exit_verified"], True)
        self.assertTrue(stage.verify_stage_plate_manifest(manifest_path, check_all_passes=True)["ok"])
        code, verified = self.run_cli_json("scene", "stage", "--verify-manifest", str(manifest_path))
        self.assertEqual((code, verified["ok"]), (0, True))
        edited = dict(manifest, layout_rev=9)
        manifest_path.write_text(json.dumps(edited), encoding="utf-8")
        self.assertIn("manifest edited", " ".join(stage.verify_stage_plate_manifest(manifest_path)["errors"]))
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        write_png(manifest_path.parent / "pass3_lineart.png", 24, 16, value=0)
        self.assertTrue(stage.verify_stage_plate_manifest(manifest_path)["ok"])
        self.assertFalse(stage.verify_stage_plate_manifest(manifest_path, check_all_passes=True)["ok"])
        crashed = stage.run_stage_build(spec_path, self.tmp / "out2", engine_exe="fake-engine",
                                        runner=lambda command, timeout_s: {"returncode": 1, "pid": None})
        self.assertFalse(crashed["ok"])
        behaviour["unmatched"] = 5
        with mock.patch.object(stage, "_pid_alive", return_value=False):
            stray = stage.run_stage_build(spec_path, self.tmp / "out3", engine_exe="fake-engine",
                                          runner=self._fake_engine(behaviour, real_pid=False))
        self.assertIn("object-id pixels", stray["errors"][0])
        behaviour.update(unmatched=0, echo_run_id=False)
        stale = stage.run_stage_build(spec_path, self.tmp / "out4", engine_exe="fake-engine",
                                      runner=self._fake_engine(behaviour))
        self.assertIn("run_id", stale["errors"][0])

    def test_default_runner_receives_the_user_resource_override(self):
        rig_home = self.use_rig_fixture()
        set_rig_keys(rig_home, angelo={"user_resources": win_path("E", "res")})
        spec_path, _ = self.stage_spec(self.tmp)
        seen = {}

        def fake_run_engine(command, timeout_s, env_overrides=None):
            seen["env"] = env_overrides
            return {"returncode": 1, "pid": None, "timed_out": False}

        with mock.patch.object(stage, "_run_engine", fake_run_engine), mock.patch.object(stage.sys, "platform", "win32"):
            stage.run_stage_build(spec_path, self.tmp / "out", engine_exe="tools/Angelo.exe")
        self.assertEqual(seen["env"], {"BLENDER_USER_RESOURCES": win_path("E", "res")})


class MockTransport(nlm.NlmTransport):
    def __init__(self, content_override=None, version="nlm version 0.19.3"):
        super().__init__(binary="nlm-mock")
        self.calls, self.sources, self.counter = [], {}, 0
        self.content_override = content_override or {}
        self.query_response = None
        self.version = version

    def call(self, action, **params):
        self.guard(action)
        self.calls.append((action, params))
        if action == "version":
            return {"text": self.version}
        if action == "notebook_create":
            return {"notebook_id": "nb-0001"}
        if action in ("alias_set", "source_rename", "source_delete"):
            return {"ok": True}
        if action == "share_status":
            return {"is_public": False, "access": "restricted"}
        if action == "source_add":
            self.counter += 1
            sid = f"src-{self.counter:03d}"
            self.sources[sid] = Path(params["file"]).read_text(encoding="utf-8")
            return {"source_id": sid}
        if action == "source_content":
            text = self.sources.get(params["source_id"], "")
            response = {"char_count": len(text), "content": text}
            hook = self.content_override.get(params["source_id"])
            return hook(response) if hook else response
        if action == "notebook_query":
            return self.query_response
        if action == "studio_create":
            return {"artifact_id": "art-1"}
        raise AssertionError(action)


class NoNetworkTransport(nlm.NlmTransport):
    def __init__(self):
        super().__init__(binary="nlm-forbidden")

    def call(self, action, **params):
        raise AssertionError(f"local-markdown backend must not call nlm ({action})")


class CanonVaultLocalTests(MisenTestCase):
    def setUp(self):
        super().setUp()
        self.work = self.tmp / "work"
        self.vault = nlm.CanonVault(self.work, NoNetworkTransport())

    def test_local_markdown_is_the_default_eight_pack_vault(self):
        result = self.vault.provision("test-work")
        self.assertEqual((result["backend"], result["alias"], result["notebook_id"]), ("local-markdown", None, None))
        self.assertEqual(len(result["pack_files_created"]), 8)
        manifest = self.vault.load()
        self.assertEqual(tuple(manifest["packs"]), nlm.CANONICAL_PACKS)
        for pack in nlm.CANONICAL_PACKS:
            self.assertTrue((self.work / "canon_packs" / f"{pack}.md").is_file())
            (self.work / "canon_packs" / f"{pack}.md").write_text(f"# {pack}\n가름끈은 셋째 권에 있다.\n",
                                                                  encoding="utf-8")
        self.assertFalse(self.vault.provision("test-work")["created"])
        first = self.vault.sync(git_sha="abc1234")
        self.assertEqual(first["backend"], "local-markdown")
        self.assertEqual([p["rev"] for p in first["packs"]], ["r0001"] * 8)
        self.assertTrue(all(p["status"] == "added" and p["source_id"] is None for p in first["packs"]))
        self.assertTrue(all(p["status"] == "unchanged" for p in self.vault.sync(git_sha="abc1234")["packs"]))
        (self.work / "canon_packs" / "P2_cast.md").write_text("# P2_cast\n도윤의 호칭이 바뀌었다.\n", encoding="utf-8")
        rotated = [p for p in self.vault.sync(git_sha="def5678")["packs"] if p["status"] == "rotated"]
        self.assertEqual(rotated, [{"pack": "P2_cast", "status": "rotated", "rev": "r0002", "source_id": None,
                                    "retired": "r0001"}])
        entry = self.vault.load()["packs"]["P2_cast"]
        self.assertEqual((entry["active"]["rev"], entry["retired"][0]["status"]), ("r0002", "superseded"))
        self.assertEqual(self.vault.retire_cleanup(), {"ok": True, "deleted": []})

    def test_local_query_ranks_lines_from_named_packs_only(self):
        self.vault.provision("test-work")
        (self.work / "canon_packs" / "P1_world.md").write_text(
            "# 세계\n귀환 제한은 03시 15분이다.\n등대는 북쪽 곶에 있다.\n", encoding="utf-8")
        (self.work / "canon_packs" / "P3_plot.md").write_text("# 줄거리\n귀환 제한을 어긴 밤이 있다.\n", encoding="utf-8")
        self.vault.sync(git_sha="abc1234")
        result = self.vault.query("귀환 제한은 몇 시인가?", packs=["P1_world"])
        self.assertEqual(result["backend"], "local-markdown")
        self.assertEqual(result["matches"][0]["text"], "귀환 제한은 03시 15분이다.")
        self.assertEqual((result["matches"][0]["pack_id"], result["matches"][0]["rev"]), ("P1_world", "r0001"))
        self.assertEqual({m["pack_id"] for m in result["matches"]}, {"P1_world"})
        with self.assertRaises(ValueError):
            self.vault.query("귀환 제한은?", packs=None)
        with self.assertRaises(ValueError):
            self.vault.query("가" * (nlm.QUERY_MAX_CHARS + 1), packs=["P1_world"])
        with self.assertRaises(ValueError):
            self.vault.verify_span("귀환 제한은 03시 15분이다.", ["P1_world"], remote=True)
        self.assertEqual(self.vault.verify_span("귀환 제한은 03시 15분이다.", ["P1_world"])["verdict"], "exact_match")
        with self.assertRaises(ValueError):
            self.vault.studio_export("data_table", confirm=True)

    def test_cli_local_provision_sync_and_query(self):
        work = str(self.work)
        code, res = self.run_cli_json("canon", "provision", "--work-dir", work, "--slug", "cli-work")
        self.assertEqual((code, res["backend"]), (0, "local-markdown"))
        (self.work / "canon_packs" / "P6_style.md").write_text("# 문체\n문장은 짧게 끊는다.\n", encoding="utf-8")
        report = self.tmp / "reports" / "sync.json"
        code, res = self.run_cli_json("canon", "sync", "--work-dir", work, "--packs", "P6_style", "--git-sha", "abc",
                                      "--report", str(report))
        self.assertEqual((code, res["packs"][0]["rev"]), (0, "r0001"))
        self.assertEqual(json.loads(report.read_text(encoding="utf-8")), res)
        code, res = self.run_cli_json("canon", "query", "--work-dir", work, "--packs", "P6_style", "--question",
                                      "문장 길이는?")
        self.assertEqual(code, 0)
        self.assertEqual(res["matches"][0]["file"], "canon_packs/P6_style.md")
        code, res = self.run_cli_json("canon", "verify-span", "--work-dir", work, "--packs", "P6_style", "--span",
                                      "문장은 짧게 끊는다.")
        self.assertEqual((code, res["verdict"]), (0, "exact_match"))
        code, res = self.run_cli_json("canon", "sync", "--work-dir", str(self.tmp / "none"))
        self.assertEqual(code, 2)


class CanonVaultSecurityTests(MisenTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.work = self.tmp / "work"
        self.vault = nlm.CanonVault(self.work, NoNetworkTransport())
        self.vault.provision("safe-work")
        (self.tmp / "outside.md").write_text("# secret\n외부 비밀 데이터\n", encoding="utf-8")

    def test_provision_rejects_invalid_slug(self) -> None:
        for bad_slug in ("", " ", "../escape", "a/b", "slug with space", "한글"):
            with self.subTest(slug=bad_slug), self.assertRaises(ValueError):
                nlm.CanonVault(self.tmp / "bad", NoNetworkTransport()).provision(bad_slug)

    def test_pack_files_rejects_traversal_and_anchors(self) -> None:
        manifest = self.vault.load()
        for bad_pattern in (
            "../*.md",
            "canon_packs/../../outside.md",
            "/etc/*.md",
            "\\Windows\\*.md",
            "C:*.md",
            "C" + ":\\outside\\*.md",
            "\\\\server\\share\\*.md",
            "canon_packs/*.md\x00",
            "   ",
        ):
            with self.subTest(pattern=bad_pattern):
                bad_manifest = {**manifest, "pack_sources": {"P1_world": [bad_pattern]}}
                with self.assertRaises(ValueError):
                    self.vault._pack_files(bad_manifest, "P1_world")

    def test_pack_files_rejects_escaping_symlink(self) -> None:
        manifest = self.vault.load()
        custom_dir = self.work / "canon_packs"
        link_file = custom_dir / "escape.md"
        try:
            os.symlink(self.tmp / "outside.md", link_file)
            symlink_created = True
        except (OSError, NotImplementedError):
            symlink_created = False

        if symlink_created:
            bad_manifest = {**manifest, "pack_sources": {"P1_world": ["canon_packs/*.md"]}}
            with self.assertRaisesRegex(ValueError, "symlink|escapes"):
                self.vault._pack_files(bad_manifest, "P1_world")

        orig_is_symlink = Path.is_symlink
        orig_resolve = Path.resolve

        def fake_is_symlink(path_obj: Path) -> bool:
            if path_obj.name == "P1_world.md":
                return True
            return orig_is_symlink(path_obj)

        def fake_resolve(path_obj: Path, strict: bool = False) -> Path:
            if path_obj.name == "P1_world.md":
                return (self.tmp / "outside.md").resolve()
            return orig_resolve(path_obj, strict=strict)

        with mock.patch.object(Path, "is_symlink", fake_is_symlink), mock.patch.object(Path, "resolve", fake_resolve):
            with self.assertRaisesRegex(ValueError, "symlink escapes"):
                self.vault._pack_files(manifest, "P1_world")

    def test_canon_vault_works_under_directory_junction_or_symlink(self) -> None:
        real_root = self.tmp / "real_storage"
        real_root.mkdir()
        link_root = self.tmp / "link_storage"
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
        work_dir = (link_root if created else real_root) / "work"
        vault = nlm.CanonVault(work_dir, NoNetworkTransport())
        prov = vault.provision("junction-work")
        self.assertEqual((prov["ok"], prov["backend"]), (True, "local-markdown"))
        (work_dir / "canon_packs" / "P1_world.md").write_text("# 세계\n정션 경로에서도 정상 동작한다.\n", encoding="utf-8")
        synced = vault.sync(git_sha="abc1234")
        self.assertTrue(synced["ok"])
        queried = vault.query("정션 경로에서도", packs=["P1_world"])
        self.assertEqual(queried["matches"][0]["text"], "정션 경로에서도 정상 동작한다.")
        self.assertEqual(vault.verify_span("정션 경로에서도 정상 동작한다.", ["P1_world"])["verdict"], "exact_match")


class CanonVaultNlmTests(MisenTestCase):
    def setUp(self):
        super().setUp()
        self.work = self.tmp / "work"
        (self.work / "canon_packs").mkdir(parents=True)
        for pack in nlm.CANONICAL_PACKS:
            (self.work / "canon_packs" / f"{pack}.md").write_text(f"# {pack}\n가름끈은 셋째 권에 있다.\n",
                                                                  encoding="utf-8")
        self.transport = MockTransport()
        self.vault = nlm.CanonVault(self.work, self.transport)
        self.vault.provision("test-work", backend="nlm")

    def test_provision_alias_rotation_and_header(self):
        manifest = self.vault.load()
        self.assertEqual((manifest["alias"], manifest["backend"], manifest["visibility"]),
                         ("misen-test-work", "nlm", "private"))
        self.assertIn(("alias_set", {"name": "misen-test-work", "notebook_id": "nb-0001"}), self.transport.calls)
        first = self.vault.sync(git_sha="abc1234")
        self.assertEqual([p["rev"] for p in first["packs"]], ["r0001"] * 8)
        header = self.transport.sources["src-001"]
        for field in ("pack_id: P1_world", "work_slug: test-work", "rev: r0001", "git_sha: abc1234", "updated_kst:",
                      "supersedes: null", "sha256:"):
            self.assertIn(field, header)
        self.assertTrue(all(p["status"] == "unchanged" for p in self.vault.sync(git_sha="abc1234")["packs"]))
        (self.work / "canon_packs" / "P2_cast.md").write_text("# P2_cast\n도윤의 호칭이 바뀌었다.\n", encoding="utf-8")
        rotated = [p for p in self.vault.sync(git_sha="def5678")["packs"] if p["status"] == "rotated"]
        self.assertEqual(rotated, [{"pack": "P2_cast", "status": "rotated", "rev": "r0002", "source_id": "src-009",
                                    "retired": "r0001"}])
        entry = self.vault.load()["packs"]["P2_cast"]
        self.assertTrue(entry["retired"][0]["title"].startswith("[RETIRED r0001]"))
        self.assertIn(("source_rename", {"source_id": "src-002", "title": "[RETIRED r0001] P2_cast r0001",
                                         "notebook_id": "nb-0001"}), self.transport.calls)
        self.assertIn("supersedes: r0001", self.transport.sources["src-009"])
        self.assertFalse(self.vault.provision("test-work", backend="nlm")["created"])

    def test_existing_manifest_alias_wins_over_the_generated_one(self):
        other = self.tmp / "other"
        other.mkdir()
        manifest = {"schema": nlm.MANIFEST_SCHEMA, "work_slug": "old-work", "alias": "crack-old-work",
                    "notebook_id": None, "packs": {p: {"active": None, "retired": []} for p in nlm.CANONICAL_PACKS}}
        (other / "nlm_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        transport = MockTransport()
        result = nlm.CanonVault(other, transport).provision("old-work", backend="nlm")
        self.assertEqual(result["alias"], "crack-old-work")
        self.assertIn(("alias_set", {"name": "crack-old-work", "notebook_id": "nb-0001"}), transport.calls)
        self.assertEqual(transport.calls[1], ("notebook_create", {"title": "crack-old-work"}))
        bound = dict(manifest, notebook_id="nb-9", alias="crack-bound")
        (other / "nlm_manifest.json").write_text(json.dumps(bound), encoding="utf-8")
        again = nlm.CanonVault(other, MockTransport()).provision("old-work", backend="nlm")
        self.assertEqual((again["created"], again["alias"], again["backend"]), (False, "crack-bound", "nlm"))

    def test_nlm_version_gate(self):
        for old in ("nlm version 0.19.2", "nlm version 0.9.9", "unknown"):
            fresh = self.tmp / f"v{abs(hash(old))}"
            with self.assertRaisesRegex(RuntimeError, "0.19.3"):
                nlm.CanonVault(fresh, MockTransport(version=old)).provision("w", backend="nlm")
        self.assertEqual(nlm.CanonVault(self.tmp / "v2", MockTransport(version="nlm 0.20.1")).require_nlm(), "0.20.1")
        self.assertEqual(nlm.parse_version("nlm version 0.19.3\nYou are on the latest version."), (0, 19, 3))

    def test_local_vault_moves_to_nlm_by_uploading_pinned_packs(self):
        work = self.tmp / "moving"
        local = nlm.CanonVault(work, NoNetworkTransport())
        local.provision("moving")
        local.sync(git_sha="abc")
        transport = MockTransport()
        remote = nlm.CanonVault(work, transport)
        self.assertEqual(remote.provision("moving", backend="nlm")["alias"], "misen-moving")
        result = remote.sync(git_sha="abc")
        self.assertEqual({p["status"] for p in result["packs"]}, {"rotated"})
        entry = remote.load()["packs"]["P1_world"]
        self.assertEqual((entry["active"]["rev"], entry["active"]["source_id"]), ("r0002", "src-001"))
        self.assertEqual(entry["retired"][0]["status"], "superseded")
        self.assertFalse(any(c[0] == "source_rename" for c in transport.calls))

    @staticmethod
    def _rendered_like_live_nlm(response):
        text = response["content"].replace("---\n", "-" * 80 + "\n", 1).replace("# ", "").replace("**", "")
        text = text.replace("> ", "").replace("\n", "\n\n \n\n")
        return {"char_count": len(text), "content": text, "source_type": "generated_text"}

    def test_rendered_fingerprint_parser(self):
        upload = "---\npack_id: P1\n---\n\n# 세계\n\n> 합성 문서\n\n**개정 설정**: 귀환 제한은 03시 15분이다.\n"
        rendered = self._rendered_like_live_nlm({"content": upload})
        self.assertEqual(nlm.render_fingerprint(rendered["content"]), nlm.render_fingerprint(upload))
        self.assertEqual(nlm.remote_matches_upload(upload, rendered), (True, None))
        truncated = {"char_count": 5, "content": upload[:40]}
        self.assertEqual(nlm.remote_matches_upload(upload, truncated), (False, "content_fingerprint_mismatch"))
        self.assertEqual(nlm.remote_matches_upload(upload, {"char_count": len(upload)}), (True, None))
        self.assertEqual(nlm.remote_matches_upload(upload, {"char_count": 1}), (False, "char_count_mismatch"))
        composed = "\uac00 \ub9c8\uc744"
        decomposed = unicodedata.normalize("NFD", composed)
        self.assertNotEqual(decomposed, composed)
        self.assertEqual(nlm.render_fingerprint(decomposed), nlm.render_fingerprint(composed.replace(" ", "")))

    def test_truncated_remote_content_is_not_activated(self):
        self.transport.content_override["src-001"] = lambda r: {"char_count": 1, "content": r["content"][:1]}
        with self.assertRaises(RuntimeError):
            self.vault.sync(packs=["P1_world"], git_sha="abc1234")
        entry = self.vault.load()["packs"]["P1_world"]
        self.assertIsNone(entry["active"])
        self.assertEqual(entry["retired"][0]["reason"], "content_fingerprint_mismatch")

    def test_count_only_response_falls_back_to_char_count(self):
        self.transport.content_override["src-001"] = lambda r: {"char_count": 1}
        with self.assertRaises(RuntimeError):
            self.vault.sync(packs=["P1_world"], git_sha="abc1234")
        self.assertEqual(self.vault.load()["packs"]["P1_world"]["retired"][0]["reason"], "char_count_mismatch")
        self.transport.content_override["src-002"] = lambda r: {"char_count": r["char_count"]}
        self.assertEqual(self.vault.sync(packs=["P1_world"], git_sha="abc1234")["packs"][0]["status"], "added")

    def test_markdown_rendered_remote_is_activated_and_verifiable(self):
        (self.work / "canon_packs" / "P1_world.md").write_text(
            "# 세계\n\n> 합성 문서\n\n**개정 설정**: 귀환 제한은 03시 15분이다.\n", encoding="utf-8")
        self.transport.content_override["src-001"] = self._rendered_like_live_nlm
        result = self.vault.sync(packs=["P1_world"], git_sha="abc1234")
        self.assertEqual(result["packs"][0]["status"], "added")
        active = self.vault.load()["packs"]["P1_world"]["active"]
        self.assertNotEqual(active["remote_char_count"], active["char_count"])
        checked = self.vault.verify_span("**개정 설정**: 귀환 제한은 03시 15분이다.", ["P1_world"], remote=True)
        self.assertEqual((checked["verdict"], checked["remote"]), ("exact_match", {"P1_world": True}))
        self.assertFalse(self.vault.verify_span("---", ["P1_world"], remote=True)["remote"]["P1_world"])

    def test_query_guards_and_cited_text_stripping(self):
        self.vault.sync(git_sha="abc1234")
        for packs in (None, []):
            with self.assertRaises(ValueError):
                self.vault.query("누가 셋째 권을 꺼냈나?", packs=packs)
        with self.assertRaises(ValueError):
            self.vault.query("누가 셋째 권을 꺼냈나?", packs=["P3_plot"], source_ids=None)
        with self.assertRaises(ValueError):
            self.vault.query("가" * 3001, packs=["P3_plot"])
        self.transport.query_response = {
            "answer": "셋째 권은 S02에서 꺼냈다 [1].",
            "citations": {"1": "src-003"},
            "references": [{"source_id": "src-003", "citation_number": n, "chunk_id": f"c{n}",
                            "cited_text": "가름끈 원문 인용 " * 400, "cited_table": None} for n in range(1, 6)],
        }
        result = self.vault.query("누가 셋째 권을 꺼냈나?", packs=["P3_plot", "P4_manuscript"])
        call = [c for c in self.transport.calls if c[0] == "notebook_query"][-1][1]
        self.assertEqual(call["source_ids"], ["src-003", "src-004"])
        self.assertTrue(call["new_conversation"])
        self.assertNotIn("references", result)
        self.assertEqual(result["citations"]["1"], {"source_id": "src-003", "pack_id": "P3_plot", "rev": "r0001"})
        self.assertGreaterEqual(result["context_saving_ratio"], 0.95)
        argv = nlm.NlmTransport.build_argv("notebook_query", {**call, "question": "q"})
        self.assertIn("--new-conversation", argv)
        self.assertEqual(argv[argv.index("--source-ids") + 1], "src-003,src-004")

    def test_query_without_active_pack_is_rejected(self):
        self.vault.sync(packs=["P1_world"], git_sha="abc1234")
        with self.assertRaises(ValueError):
            self.vault.query("세계 규칙은?", packs=["P1_world", "P3_plot"])

    def test_public_share_is_hard_blocked(self):
        with self.assertRaises(PermissionError):
            self.vault.share_public()
        for action in ("notebook_share_public", "share_public", "set_public"):
            with self.assertRaises(PermissionError):
                self.transport.call(action, notebook_id="nb-0001")
        with self.assertRaises(PermissionError):
            nlm.NlmTransport.guard("anything", ["share", "public", "nb-0001"])
        with self.assertRaises(PermissionError):
            nlm.NlmTransport.guard("anything", ["notebook", "x", "--public"])

    def test_studio_export_spoiler_safe_and_confirm(self):
        self.vault.sync(git_sha="abc1234")
        with self.assertRaises(PermissionError):
            self.vault.studio_export("reader_briefing", confirm=True)
        with self.assertRaises(PermissionError):
            self.vault.studio_export("data_table", spoiler_safe=True)
        briefing = self.vault.studio_export("reader_briefing", spoiler_safe=True, confirm=True)
        self.assertEqual(briefing["included_packs"], ["P1_world", "P2_cast"])
        self.assertIn("P4_manuscript", briefing["excluded_packs"])
        table = self.vault.studio_export("data_table", packs=["P1_world", "P3_plot", "P4_manuscript", "P6_style"],
                                         spoiler_safe=True, confirm=True)
        self.assertEqual((table["included_packs"], table["excluded_packs"]),
                         (["P1_world", "P6_style"], ["P3_plot", "P4_manuscript"]))

    def test_verify_span_cap_and_retire_cleanup_confirm(self):
        self.vault.sync(git_sha="abc1234")
        self.assertEqual(self.vault.verify_span("가름끈은 셋째 권에 있다.", ["P4_manuscript"], remote=True)["verdict"],
                         "exact_match")
        self.assertEqual(self.vault.verify_span("없는 문장이다.", ["P4_manuscript"])["verdict"], "not_found")
        with self.assertRaises(ValueError):
            self.vault.verify_span("가" * (nlm.VERIFY_SPAN_MAX_CHARS + 1))
        (self.work / "canon_packs" / "P8_decisions.md").write_text("# P8\n기각 사유 추가\n", encoding="utf-8")
        self.vault.sync(packs=["P8_decisions"], git_sha="def5678")
        with self.assertRaises(PermissionError):
            self.vault.retire_cleanup()
        result = self.vault.retire_cleanup(confirm=True)
        self.assertEqual([d["rev"] for d in result["deleted"]], ["r0001"])
        self.assertEqual(self.vault.load()["packs"]["P8_decisions"]["retired"][0]["status"], "deleted")

    def test_subprocess_transport_mapping_and_cli_exit_codes(self):
        seen = []

        class Proc:
            returncode, stderr = 0, ""
            stdout = json.dumps({"notebook_id": "nb-cli"})

        def runner(argv, **kwargs):
            seen.append(argv)
            return Proc()
        transport = nlm.NlmTransport(binary="nlm-test", runner=runner)
        self.assertEqual(transport.call("notebook_create", title="misen-x"), {"notebook_id": "nb-cli"})
        self.assertEqual(seen[0], ["nlm-test", "notebook", "create", "misen-x", "--json"])
        self.assertIn("--wait", nlm.NlmTransport.build_argv("source_add", {"notebook_id": "nb", "file": "f.txt",
                                                                           "title": "P1_world r0001"}))
        self.vault.sync(packs=["P8_decisions"], git_sha="abc")
        (self.work / "canon_packs" / "P8_decisions.md").write_text("# P8\n바뀜\n", encoding="utf-8")
        self.vault.sync(packs=["P8_decisions"], git_sha="def")
        with mock.patch.dict("os.environ", {"NLM_EXE": "nlm-fake"}), \
                mock.patch.object(nlm, "NlmTransport", lambda binary: self.transport):
            code, out, _ = self.run_cli("canon", "retire-cleanup", "--work-dir", str(self.work))
            self.assertEqual(code, 2)
            self.assertIn("approval_required", out)
            code, res = self.run_cli_json("canon", "retire-cleanup", "--work-dir", str(self.work), "--confirm")
            self.assertEqual((code, len(res["deleted"])), (0, 1))

    def test_nlm_executable_lookup(self):
        rig_home = self.use_rig_fixture()
        from misen.rig import load_rig

        with mock.patch.object(nlm.Path, "home", return_value=self.tmp), \
                mock.patch("shutil.which", return_value=None):
            self.assertIsNone(nlm.resolve_nlm_exe(None, load_rig()))
            set_rig_keys(rig_home, nlm={"exe": "rig-nlm"})
            self.assertEqual(nlm.resolve_nlm_exe(None, load_rig()), "rig-nlm")
            with mock.patch.dict("os.environ", {"NLM_EXE": "env-nlm"}):
                self.assertEqual(nlm.resolve_nlm_exe(None, load_rig()), "env-nlm")
                self.assertEqual(nlm.resolve_nlm_exe("flag-nlm", load_rig()), "flag-nlm")


class ColabBurstTests(MisenTestCase):
    def test_gpu_whitelist(self):
        for gpu in ("A100-80GB", "V100", "l4", "", "TPU"):
            with self.assertRaises(ValueError):
                colab.validate_gpu(gpu)
        self.assertEqual(colab.ALLOWED_COLAB_GPUS, ("T4", "L4", "G4", "H100", "A100"))
        with self.assertRaises(ValueError):
            colab.build_colab_run_spec("comfy_batch_farm", "job.py", gpu="A100-80GB")
        with self.assertRaises(ValueError):
            colab.build_colab_run_spec("anima_lora_train", "train.py", gpu="T4")

    def test_task_presets_trellis_mit_and_hunyuan_block(self):
        spec = colab.build_colab_run_spec("trellis2_glb", "jobs/invented_trellis_job.py", script_args=["concept.png"])
        self.assertTrue(spec["dry_run"])
        self.assertEqual(spec["gpu"], "L4")
        self.assertEqual((spec["model"], spec["model_license"]), ("TRELLIS.2", "MIT"))
        self.assertEqual(spec["argv"][:5], ["colab", "--auth=adc", "run", "--gpu", "L4"])
        self.assertEqual(spec["argv"][5:7], ["--timeout", "10800.0"])
        self.assertNotIn("--keep", spec["argv"])
        self.assertTrue(spec["session_name"].startswith("misen-trellis2-glb-"))
        self.assertEqual(colab.build_colab_run_spec("anima_lora_train", "train.py", gpu="A100")["gpu"], "A100")
        with self.assertRaises(PermissionError):
            colab.build_colab_run_spec("trellis2_glb", "job.py", model="Hunyuan3D-2.1")
        with self.assertRaises(PermissionError):
            colab.build_colab_run_spec("comfy_batch_farm", "job.py", payload={"mesh_model": "hunyuan3d_2_1"})
        with self.assertRaises(ValueError):
            colab.build_colab_run_spec("trellis2_glb", "job.py", model="InventedMesh-1")

    def test_hunyuan_block_survives_an_operator_override(self):
        rig_home = self.use_rig_fixture()
        override = json.loads((rig_home / "policies" / "rights_override.json").read_text(encoding="utf-8"))
        for rules in override["track_policies"].values():
            rules.update(unrecorded_license_policy="allow_by_default", explicit_nc_model_weights="allow",
                         explicit_nc_other_assets="allow")
        (rig_home / "policies" / "rights_override.json").write_text(json.dumps(override), encoding="utf-8")
        with self.assertRaises(PermissionError):
            colab.build_colab_run_spec("comfy_batch_farm", "Hunyuan3D_job.py")

    def test_canary_gate(self):
        with self.assertRaises(colab.CanaryRequiredError):
            colab.build_colab_run_spec("comfy_batch_farm", "job.py", batch_count=40)
        now = datetime.now(timezone.utc)
        receipt = self.tmp / "canary.json"
        script = self.tmp / "farm_job.py"
        script.write_text("print('invented job')\n", encoding="utf-8")
        good = {"task": "comfy_batch_farm", "batch_count": 1, "status": "succeeded", "qa_passed": True,
                "script_sha256": colab._sha256_file(script), "completed_at": now.isoformat()}

        def attempt(**changes):
            receipt.write_text(json.dumps({**good, **changes}), encoding="utf-8")
            return colab.build_colab_run_spec("comfy_batch_farm", str(script), batch_count=40, canary_receipt=receipt)
        self.assertTrue(attempt()["gates"]["canary"])
        for bad in ({"qa_passed": False}, {"batch_count": 2}, {"task": "trellis2_glb"}, {"script_sha256": "0" * 64},
                    {"completed_at": (now - timedelta(days=30)).isoformat()}, {"completed_at": "yesterday"}):
            with self.assertRaises(colab.CanaryRequiredError, msg=str(bad)):
                attempt(**bad)
        receipt.write_text(json.dumps({**good, "script": "missing_job.py"}), encoding="utf-8")
        self.assertTrue(colab.build_colab_run_spec("comfy_batch_farm", "missing_job.py", batch_count=3,
                                                   canary_receipt=receipt)["gates"]["canary"])

    def test_billing_gate(self):
        for caps in ({"max_compute_units": float("nan"), "max_wall_minutes": 60},
                     {"max_compute_units": float("inf"), "max_wall_minutes": 60},
                     {"max_compute_units": 5, "max_wall_minutes": True},
                     {"max_compute_units": 0, "max_wall_minutes": 60},
                     {"max_compute_units": 10, "max_wall_minutes": 240}):
            with self.assertRaises(colab.BillingGateError, msg=str(caps)):
                colab.build_colab_run_spec("comfy_batch_farm", "job.py", live=True, billing_approved=True, **caps)
        with self.assertRaises(colab.BillingGateError):
            colab.build_colab_run_spec("comfy_batch_farm", "job.py", live=True)
        live = colab.build_colab_run_spec("comfy_batch_farm", "job.py", live=True, billing_approved=True,
                                          max_compute_units=10, max_wall_minutes=60)
        self.assertFalse(live["dry_run"])
        self.assertEqual(live["timeout_s"], 3600)

    def test_generic_sensitive_data_scan(self):
        email = "@".join(("someone", "example.invalid"))
        for payload in ({"src": "//nas-box/share/a.png"}, {"src": "/volume1/share/a.png"}, {"owner": email},
                        {"id": "-".join(("900101", "1234567"))}, {"env": "api_key = abc"}):
            with self.assertRaises(PermissionError, msg=str(payload)):
                colab.build_colab_run_spec("comfy_batch_farm", "job.py", payload=payload)
        self.assertTrue(colab.build_colab_run_spec("comfy_batch_farm", "job.py",
                                                   payload={"note": "fixture secret term in a plain note"})["ok"])

    def test_ring1_keywords_extend_the_scan_without_appearing_in_ring0(self):
        self.use_rig_fixture()
        for text in ("Fixture-Secret-Term", "a fixture-secret -term inside"):
            with self.assertRaises(PermissionError) as caught:
                colab.build_colab_run_spec("comfy_batch_farm", "job.py", payload={"note": text})
            self.assertIn(colab.KEYWORD_LABEL, str(caught.exception))
            self.assertNotIn("fixture-secret-term", str(caught.exception).lower())
        with self.assertRaises(PermissionError):
            colab.build_colab_run_spec("comfy_batch_farm", "job.py", script_args=["fixture-secret-term.png"])
        source = inspect.getsource(colab)
        self.assertNotIn("fixture-secret-term", source)
        self.assertIsNone(re.search(r"[가-힣]", source), "Ring 0 Colab runner must not carry Hangul keywords")

    def test_cli_dry_run_live_gate_execute_and_orphan_check(self):
        code, res = self.run_cli_json("scene", "colab", "--task", "comfy_batch_farm", "--script", "job.py")
        self.assertEqual((code, res["dry_run"]), (0, True))
        code, res = self.run_cli_json("scene", "colab", "--task", "anima_lora_train", "--script", "job.py",
                                      "--auth", "oauth2")
        self.assertEqual((code, res["dry_run"], res["argv"][:3]), (0, True, ["colab", "--auth=oauth2", "run"]))
        self.assertEqual(colab.parse_sessions_output("[colab] No active sessions found on server."), [])
        code, res = self.run_cli_json("scene", "colab", "--task", "comfy_batch_farm", "--script", "job.py", "--live")
        self.assertEqual((code, res["error_type"]), (2, "BillingGateError"))
        code, res = self.run_cli_json("scene", "colab", "--task", "comfy_batch_farm", "--script", "job.py",
                                      "--gpu", "V100")
        self.assertEqual((code, res["error_type"]), (2, "ValueError"))
        code, res = self.run_cli_json("scene", "colab", "--task", "trellis2_glb", "--script", "job.py",
                                      "--model", "Hunyuan3D-2.1")
        self.assertEqual((code, res["error_type"]), (1, "PermissionError"))
        dry = colab.build_colab_run_spec("comfy_batch_farm", "job.py")
        with self.assertRaises(colab.BillingGateError):
            colab.execute_colab_run(dry)
        calls = []

        def runner(argv, timeout_s):
            calls.append(argv)
            return {"returncode": 0, "stdout": "No active sessions" if argv[-1] == "sessions" else "done", "stderr": ""}
        live = colab.build_colab_run_spec("comfy_batch_farm", "job.py", live=True, billing_approved=True,
                                          max_compute_units=5, max_wall_minutes=30)
        result = colab.execute_colab_run(live, runner=runner)
        self.assertTrue(result["ok"])
        self.assertEqual(calls[0][:3], ["colab", "--auth=adc", "run"])
        self.assertEqual(calls[1][-3:], ["stop", "-s", live["session_name"]])
        self.assertEqual(calls[2][-1], "sessions")
        tampered = {**dry, "dry_run": False}
        with self.assertRaises(colab.BillingGateError):
            colab.execute_colab_run(tampered, runner=runner)
        forged = {**dry, "dry_run": False}
        forged["spec_digest"] = colab.spec_digest(forged)
        with self.assertRaises(colab.BillingGateError):
            colab.execute_colab_run(forged, runner=runner)
        timeline = []

        def slow(argv, timeout_s):
            timeline.append((argv[-1] if argv[-1] == "sessions" else argv[2], timeout_s))
            if argv[2] == "run":
                raise subprocess.TimeoutExpired(argv, timeout_s)
            return {"returncode": 0, "stdout": "", "stderr": ""}
        timed = colab.execute_colab_run(live, runner=slow)
        self.assertTrue(timed["timed_out"])
        self.assertFalse(timed["ok"])
        self.assertEqual([step for step, _ in timeline], ["run", "stop", "sessions"])
        self.assertEqual(timeline[0][1], 30 * 60 + colab.LOCAL_GRACE_S)
        broken = colab.verify_zero_orphan_sessions(
            runner=lambda argv, timeout_s: {"returncode": 1, "stdout": "", "stderr": "401 unauthorized"})
        self.assertFalse(broken["ok"])
        self.assertIn("exit 1", broken["error"])
        orphan = colab.verify_zero_orphan_sessions("NAME  GPU\nmisen-x [?] L4\n")
        self.assertEqual([s["name"] for s in orphan["orphans"]], ["misen-x"])


if __name__ == "__main__":
    unittest.main()
