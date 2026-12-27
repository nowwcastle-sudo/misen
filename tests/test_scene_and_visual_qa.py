"""Visual QA (Gate 1A), prompt canonicalizer, rights audit and studio graph guards.

Every image is synthetic and generated here. Nothing talks to ComfyUI, Blender or a judge model.
"""
from __future__ import annotations

import contextlib
import copy
import inspect
import io
import json
import re
import struct
import subprocess
import sys
import unittest
import unittest.mock
import zlib
from pathlib import Path

from tests.base import MisenTestCase, requires_visual

from misen import gate, prompt_canon, rig, studio_graph, visual_qa

FACE = [120, 30, 160, 80]
ALL_CAPABILITIES = ["anima_dual_prompt", "ref_adapter_v2", "snap_ref_stitch_2p", "anima_lllite_depth_lineart",
                    "pixel_decoder_x2", "anima_nag", "anima_mod_guidance", "spectrum_ksampler"]
LOSSLESS_PROFILE = "anima_base_clean"


def write_png(path: Path, width: int, height: int, value: int = 90) -> Path:
    """A real RGB PNG written with the standard library."""
    path.parent.mkdir(parents=True, exist_ok=True)
    row = b"\x00" + bytes([value]) * (width * 3)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))
    return path


def fake_webp(path: Path, chunk: bytes, size: int, width: int = 64, height: int = 48) -> Path:
    """RIFF/WEBP bytes with a valid first-chunk header of the given kind, zero padded to ``size`` bytes."""
    if chunk == b"VP8L":
        payload = b"\x2f" + struct.pack("<I", (width - 1) | ((height - 1) << 14))
    else:
        payload = b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", width, height)
    body = chunk + struct.pack("<I", size - 20) + payload
    body += b"\x00" * (size - 12 - len(body))
    path.write_bytes(b"RIFF" + struct.pack("<I", size - 8) + b"WEBP" + body)
    return path


def anima_profile(**changes) -> dict:
    profile = copy.deepcopy(rig.read_resource_json("profiles", "templates", "anima_base_clean.json"))
    profile["verified_capabilities"] = list(ALL_CAPABILITIES)
    profile.update(changes)
    return profile


class StdlibVisualQaTests(MisenTestCase):
    """Behaviour that needs neither Pillow nor numpy."""

    def test_module_imports_without_pixel_libraries(self):
        code = ("import sys\nsys.modules['numpy'] = None\nsys.modules['PIL'] = None\n"
                "import misen.visual_qa as v\nassert v.have_pixel_libs() is False\nprint('ok')")
        proc = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                              capture_output=True, text=True)
        self.assertEqual((proc.returncode, proc.stdout.strip()), (0, "ok"), proc.stderr)

    def test_no_force_keep_anywhere(self):
        source = inspect.getsource(visual_qa)
        self.assertNotIn("force_keep", source.lower())
        for func in (visual_qa.inspect_image, visual_qa.inspect_batch, visual_qa.run_gate_1a):
            self.assertNotIn("force_keep", inspect.signature(func).parameters)
        res = visual_qa.inspect_image(write_png(self.tmp / "cut.png", 150, 100), kind="card", geometry_only=True)
        self.assertNotIn("force_keep", json.dumps(res))
        for kind in ("prose", "visual"):
            text = rig.resource("profiles", "rubrics", f"{kind}_rubric.json").read_text(encoding="utf-8")
            self.assertNotIn("force_keep", text.lower())

    def test_header_parsing_geometry_and_resolution_floors(self):
        cover = write_png(self.tmp / "cover.png", 200, 300)
        self.assertEqual(visual_qa.read_image_dimensions(cover), (200, 300))
        self.assertTrue(visual_qa.inspect_image(cover, kind="cover", geometry_only=True)["ok"])
        wrong = visual_qa.inspect_image(cover, kind="card", geometry_only=True)
        self.assertFalse(wrong["ok"])
        self.assertIn("비율 불일치", wrong["errors"][0])
        small = visual_qa.inspect_image(cover, kind="cover", require_2k=True, geometry_only=True)
        self.assertIn("2K 미만", " ".join(small["errors"]))
        banner3 = write_png(self.tmp / "b3.png", 300, 100)
        self.assertTrue(visual_qa.inspect_image(banner3, kind="banner3", geometry_only=True)["ok"])
        missing = visual_qa.inspect_image(self.tmp / "nope.png", kind="cover")
        self.assertFalse(missing["ok"])
        junk = self.tmp / "junk.bin"
        junk.write_bytes(b"not an image")
        with self.assertRaises(ValueError):
            visual_qa.read_image_dimensions(junk)

    def test_webp_delivery_is_lossless_and_capped(self):
        limit = visual_qa.MAX_WEBP_BYTES
        self.assertEqual(limit, 4_850_000)
        self.assertEqual(limit, studio_graph.MAX_WEBP_BYTES)
        at_cap = fake_webp(self.tmp / "at_cap.webp", b"VP8L", limit)
        over = fake_webp(self.tmp / "over.webp", b"VP8L", limit + 1)
        lossy = fake_webp(self.tmp / "lossy.webp", b"VP8 ", 4096)
        self.assertEqual(visual_qa.webp_delivery_errors(at_cap, "card"), [])
        self.assertIn(str(limit), " ".join(visual_qa.webp_delivery_errors(over, "card")))
        self.assertIn("VP8L", " ".join(visual_qa.webp_delivery_errors(lossy, "card")))
        self.assertEqual(visual_qa.webp_delivery_errors(lossy, "cover"), [])
        self.assertEqual(visual_qa.webp_delivery_errors(write_png(self.tmp / "x.png", 8, 8), "card"), [])
        res = visual_qa.inspect_image(lossy, kind="any", geometry_only=True, webp_delivery=True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["metrics"]["chunk"], "VP8")

    def test_fixed_gate_dimensions(self):
        cut = write_png(self.tmp / "cut.png", 1536, 1024)
        res = visual_qa.inspect_image(cut, kind="card", geometry_only=True, fixed_gate=True)
        self.assertFalse(res["ok"])
        self.assertIn("고정 규격 불일치", "\n".join(res["errors"]))

    def test_anatomy_boxes_block_defects_and_protect_perspective(self):
        def check(boxes):
            return visual_qa.check_anatomy_boxes(boxes, 288, 192)

        mini = check({"face_bbox": FACE, "hand_bboxes": [[60, 100, 70, 110]]})
        self.assertFalse(mini["ok"])
        self.assertIn("미니 손", " ".join(mini["errors"]))
        cut = check({"face_bbox": FACE, "hand_bboxes": [[260, 100, 288, 140]]})
        self.assertIn("경계에 잘림", " ".join(cut["errors"]))
        near = check({"face_bbox": FACE, "hand_bboxes": [[60, 100, 95, 140]], "shoulder_width_px": 64,
                      "limb_lengths_px": [80, 60]})
        self.assertTrue(near["ok"])
        self.assertEqual(near["warnings"], [])
        self.assertEqual(near["metrics"]["hands"][0]["class"], "near_camera")
        self.assertEqual(near["metrics"]["hands"][0]["box_max_over_face_h"], 0.8)
        self.assertEqual(near["metrics"]["shoulder_over_face_w"], 1.6)
        giant = check({"face_bbox": FACE, "hand_bboxes": [[40, 90, 115, 165]], "limb_lengths_px": [90, 30]})
        self.assertTrue(giant["ok"], "2D boxes cannot tell depth: warn and let the judge decide")
        self.assertEqual(len(giant["warnings"]), 2)
        self.assertIn("좁은 어깨", " ".join(check({"face_bbox": FACE, "shoulder_width_px": 40})["warnings"]))
        for bad in ({"face_bbox": FACE, "hand_bboxes": [[1, 2, 3]]},
                    {"face_bbox": FACE, "hand_bboxes": [[10, 10, 400, 20]]},
                    {"face_bbox": FACE, "hand_bboxes": [[20, 20, 10, 30]]},
                    {"hand_bboxes": [[10, 10, 20, 20]]},
                    {"face_bbox": FACE, "limb_lengths_px": [10]},
                    {"face_bbox": FACE, "hand_bboxes": "x"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check(bad)

    def test_holistic_verdict_validation(self):
        def verdict(**changes):
            base = {"cut_id": "cut_07", "verdict": "PASS", "summary": "checked at 1:1", "blockers": [], "minors": [],
                    "author": "owner"}
            return {**base, **changes}

        def check(value, sha=None):
            return visual_qa.check_holistic_verdict(value, "cut_07", image_sha256=sha)

        self.assertEqual((check(verdict())["status"], check(verdict())["provenance"]), ("pass", "owner"))
        for author in ({"author": "agent"}, {"author": None}):
            with self.subTest(author=author):
                result = check(verdict(**author))
                self.assertEqual((result["status"], result["provenance"]), ("owner_review", "hand_written"))
        unattributed = dict(verdict())
        del unattributed["author"]
        self.assertEqual(check(unattributed)["author"], "unrecorded")
        self.assertEqual(check(verdict(author="agent", verdict="REJECT", blockers=[
            {"category": "HAND_ANATOMY", "location": "x", "detail": "y"}]))["status"], "fail")
        report = {"ok": True, "provenance": "gate-spawned", "verdict": "PASS", "submission_sha256": "a" * 64,
                  "blockers": [], "minors": [], "summaries": ["no defect at the five spots"]}
        judged = check(report, "a" * 64)
        self.assertEqual((judged["status"], judged["provenance"]), ("pass", "judge_run"))
        self.assertIn("다른 바이트", " ".join(check(report, "b" * 64)["errors"]))
        self.assertIn("사유", " ".join(check({**report, "summaries": []}, "a" * 64)["errors"]))
        cases = (
            (verdict(cut_id="cut_08"), "다른 컷"),
            (verdict(verdict="REJECT", blockers=[{"category": "HAND_ANATOMY", "location": "viewer-right", "detail": "six"}]),
             "HAND_ANATOMY"),
            (verdict(blockers=[{"category": "OUTFIT_DRIFT", "location": "x", "detail": "y"}]), "holistic REJECT"),
            (verdict(blockers=[{"category": "VIBES", "location": "x", "detail": "y"}]), "알 수 없는"),
            (verdict(verdict="ERROR"), "PASS/REJECT"),
            (verdict(summary=" "), "사유"),
        )
        for value, needle in cases:
            with self.subTest(needle=needle):
                result = check(value)
                self.assertEqual(result["status"], "fail")
                self.assertIn(needle, " ".join(result["errors"]))
        self.assertEqual(check([])["status"], "fail")

    def test_rubrics_match_role_documents_and_gate_keys(self):
        for kind, role in (("prose", "prose-critic"), ("visual", "visual-judge")):
            rubric, sha = gate.load_rubric(kind)
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
            role_text = rig.resource("roles", f"{role}.md").read_text(encoding="utf-8")
            in_role = re.findall(r"^- `([A-Z][A-Z0-9_]+)`:", role_text, flags=re.M)
            self.assertEqual(rubric["blocker_categories"], in_role)
            self.assertEqual(set(rubric["category_definitions"]), set(in_role))
            self.assertEqual(rubric["kind"], kind)
            self.assertEqual(rubric["role"], role)
            self.assertEqual(len(gate._angles(kind, rubric, 3)), 3)
            self.assertEqual(gate._angles(kind, rubric, 1), [gate.HOLISTIC])
            for angle in gate._angles(kind, rubric, 3):
                self.assertTrue(angle["id"] and angle["focus"])
            self.assertEqual(rubric["angles"][0]["id"], gate.DEFAULT_ANGLES[kind][0]["id"])
        self.assertEqual(visual_qa.judge_rubric()["blocker_categories"], gate.load_rubric("visual")[0]["blocker_categories"])

    def test_scene_qa_command_is_registered_with_visual_flag(self):
        from misen.__main__ import build_cli

        args = build_cli().parser.parse_args(["scene", "qa", "--image", "x.png", "--gate-1a"])
        self.assertIs(args.func, visual_qa._cmd_qa)
        self.assertTrue(args.visual)
        self.assertTrue(args.gate_1a)

    def qa(self, *argv: str) -> tuple[int, dict]:
        """Run the ``scene qa`` handler directly (the pixel-library re-exec is not under test here)."""
        from misen.__main__ import build_cli

        args = build_cli().parser.parse_args(["scene", "qa", *argv])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = args.func(args)
        return code, json.loads(out.getvalue())

    def test_cli_geometry_exit_codes(self):
        cover = write_png(self.tmp / "cover.png", 200, 300)
        code, report = self.qa("--image", str(cover), "--kind", "cover", "--geometry-only")
        self.assertEqual(code, 0, report)
        self.assertTrue(report["ok"])
        code, report = self.qa("--image", str(cover), "--kind", "card", "--geometry-only")
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])
        code, report = self.qa("--image", str(self.tmp / "missing.bin"), "--geometry-only")
        self.assertEqual(code, 1)
        code, report = self.qa("--image", str(cover), "--gate-1a", "--geometry-only")
        self.assertEqual((code, report["exit"]), (2, 2))
        out = self.tmp / "report.json"
        self.qa("--image", str(cover), "--geometry-only", "--out", str(out))
        self.assertTrue(json.loads(out.read_text(encoding="utf-8"))["ok"])

    def test_batch_geometry_receipt_shape(self):
        root = self.tmp / "batch"
        write_png(root / "cut_a.png", 150, 100)
        write_png(root / "cut_b.png", 100, 100)
        plan = {"spec_hash": "a" * 64, "assets": [{"asset_id": "cut_a", "kind": "card"},
                                                  {"asset_id": "cut_b", "kind": "card"},
                                                  {"asset_id": "cut_c", "kind": "card"}]}
        report = visual_qa.inspect_batch(root, plan, geometry_only=True)
        self.assertFalse(report["ok"])
        self.assertEqual(report["results"]["cut_a"]["ok"], True)
        self.assertEqual(report["results"]["cut_a"]["image_sha256"], rig.sha256_file(root / "cut_a.png"))
        self.assertIn("비율 불일치", " ".join(report["results"]["cut_b"]["errors"]))
        self.assertEqual(report["results"]["cut_c"]["errors"], ["파일 누락"])
        receipt = json.loads((root / "qa" / "reroll_queue.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["spec_hash"], "a" * 64)
        self.assertFalse(receipt["pixel_qa"])
        self.assertNotIn("force_keep", receipt)
        with self.assertRaises(ValueError):
            visual_qa.inspect_batch(root, {"assets": [{"asset_id": "cut_a"}, {"asset_id": "cut_a"}]}, geometry_only=True)


class SyntheticImages:
    """Synthetic watercolor-like and deep-shadow images plus baseline helpers for pixel tests."""

    H, W = 192, 288

    def _watercolor(self, seed: int):
        import numpy as np

        rng = np.random.default_rng(seed)
        yy, xx = np.mgrid[0:self.H, 0:self.W].astype(np.float64)
        img = np.stack([228 - 30 * yy / self.H, 214 - 10 * xx / self.W, 200 + 20 * yy / self.H], -1)
        for _ in range(5):
            cy, cx, r = rng.uniform(30, self.H - 30), rng.uniform(30, self.W - 30), rng.uniform(18, 40)
            blob = np.exp(-(((yy - cy) ** 2 + (xx - cx) ** 2) / (2 * r * r)))[..., None]
            img = img * (1 - 0.45 * blob) + rng.uniform(90, 200, 3) * 0.45 * blob
        for _ in range(4):
            y0 = int(rng.uniform(20, self.H - 20))
            img[y0:y0 + 1, int(self.W * 0.1):int(self.W * 0.8)] = (70, 60, 80)
        img += rng.normal(0, 0.8, img.shape)
        return np.clip(img, 0, 255).astype(np.uint8)

    def _noir(self, seed: int):
        import numpy as np

        rng = np.random.default_rng(seed)
        yy, xx = np.mgrid[0:self.H, 0:self.W].astype(np.float64)
        img = np.full((self.H, self.W, 3), 2.0)
        for _ in range(3):
            cy, cx = rng.uniform(40, self.H - 40), rng.uniform(40, self.W - 40)
            ry, rx = rng.uniform(20, 50), rng.uniform(15, 35)
            inside = ((yy - cy) / ry) ** 2 + ((xx - cx) / rx) ** 2 < 1
            img[inside] = (18, 16, 22)
            img[inside & (xx > cx + rx * 0.55)] = (235, 220, 200)
        img[(yy > self.H * 0.62) & (((xx + yy) // 9) % 2 == 0)] = (60, 55, 70)
        img += rng.normal(0, 0.6, img.shape)
        return np.clip(img, 0, 255).astype(np.uint8)

    def _save(self, arr, name: str) -> Path:
        from PIL import Image

        path = self.tmp / name
        Image.fromarray(arr).save(path)
        return path

    def _baseline(self, make, name: str, **extra) -> dict:
        paths = [self._save(make(seed), f"{name}_{seed}.png") for seed in range(6)]
        baseline = visual_qa.calibrate_stage0_distribution(paths)
        baseline.pop("samples")
        return {"qa_calibration_baseline": baseline, **extra}


@requires_visual
class GateOneAPixelTests(SyntheticImages, MisenTestCase):
    def test_flat_region_noise_isolates_decoder_grain(self):
        import numpy as np

        yy, xx = np.mgrid[0:128, 0:128]
        smooth = 120 + 40 * np.sin(xx / 30.0)
        ringing = smooth + ((yy + xx) % 2 * 2 - 1) * 8
        clean = visual_qa.compute_flat_region_noise(smooth)
        dirty = visual_qa.compute_flat_region_noise(ringing)
        self.assertLess(clean["flat_noise_laplacian_std"], 1.0)
        self.assertGreater(dirty["flat_noise_laplacian_std"], 20 * max(clean["flat_noise_laplacian_std"], 1.0))
        self.assertEqual(dirty["patches_total"], 16)
        self.assertEqual(dirty["patch_size"], visual_qa.FLAT_PATCH_PX)
        self.assertGreater(clean["patches_used"], 0)
        with self.assertRaises(ValueError):
            visual_qa.compute_flat_region_noise(np.zeros((4, 4)))

    def test_relative_z_score_passes_family_and_fails_blur_crush_and_grain(self):
        import numpy as np
        from PIL import Image, ImageFilter

        wc = self._baseline(self._watercolor, "wc")
        self.assertEqual(wc["qa_calibration_baseline"]["n_samples"], 6)
        self.assertEqual(wc["qa_calibration_baseline"]["z_score_floor"], visual_qa.Z_SCORE_FLOOR)
        noir = self._baseline(self._noir, "noir", dark_clip_policy="chiaroscuro_exempt_relative_zscore")
        good = self._save(self._watercolor(101), "good.png")
        judged = visual_qa.inspect_image_relative(good, wc, kind="card")
        self.assertTrue(judged["ok"], judged)
        self.assertEqual(judged["status"], "judged")
        self.assertEqual(set(judged["metrics"]), {"tenengrad", "dark_ratio", "chroma", "flat_noise"})

        dark = self._save(self._noir(101), "dark.png")
        noir_result = visual_qa.inspect_image_relative(dark, noir)
        self.assertTrue(noir_result["ok"], noir_result)
        self.assertEqual(noir_result["policy"], "chiaroscuro_exempt_relative_zscore")
        self.assertGreater(noir_result["metrics"]["dark_ratio"], visual_qa.DARK_MAX)
        unfair = visual_qa.inspect_image_relative(dark, wc)
        self.assertFalse(unfair["ok"])
        self.assertIn("black crush", unfair["errors"][0])

        blurred = np.asarray(Image.fromarray(self._watercolor(101)).filter(ImageFilter.BoxBlur(3)))
        blur = visual_qa.inspect_image_relative(self._save(blurred, "blur.png"), wc)
        self.assertFalse(blur["ok"])
        self.assertLess(blur["z_scores"]["tenengrad"], visual_qa.Z_SCORE_FLOOR)

        yy, xx = np.mgrid[0:self.H, 0:self.W]
        ring = np.clip(self._watercolor(101).astype(int) + ((yy + xx) % 2 * 2 - 1)[..., None] * 9, 0, 255).astype(np.uint8)
        ringing = visual_qa.inspect_image_relative(self._save(ring, "ring.png"), wc)
        self.assertFalse(ringing["ok"])
        self.assertIn("grain/ringing", " ".join(ringing["errors"]))
        self.assertGreater(ringing["z_scores"]["tenengrad"], visual_qa.Z_SCORE_FLOOR,
                           "global Tenengrad alone misses this ringing")

    def test_uncalibrated_baseline_is_pending_not_judged(self):
        good = self._save(self._watercolor(5), "good.png")
        profile = rig.read_resource_json("profiles", "templates", "anima_base_clean.json")
        pending = visual_qa.inspect_image_relative(good, profile)
        self.assertEqual((pending["ok"], pending["status"]), (False, "pending_calibration"))
        zero_spread = {"tenengrad_mean": 5.0, "tenengrad_std": 0, "dark_ratio_mean": 0.1, "dark_ratio_std": 1.0,
                       "flat_noise_laplacian_ceiling": 3.0}
        self.assertEqual(visual_qa.inspect_image_relative(good, zero_spread)["status"], "pending_calibration")
        with self.assertRaises(ValueError):
            visual_qa.calibrate_stage0_distribution([good])

    def test_calibration_applies_std_floors_and_flat_noise_ceiling(self):
        flat = [self._save(self._watercolor(7), f"same_{i}.png") for i in range(3)]
        baseline = visual_qa.calibrate_stage0_distribution(flat)
        self.assertEqual(baseline["tenengrad_std"], max(visual_qa.STD_FLOORS["tenengrad"][1],
                                                        visual_qa.STD_FLOORS["tenengrad"][0] * baseline["tenengrad_mean"]))
        self.assertAlmostEqual(baseline["flat_noise_laplacian_ceiling"],
                               baseline["flat_noise_mean"] + 3 * baseline["flat_noise_std"], places=3)
        self.assertEqual(len(baseline["samples"]), 3)

    def test_lightbox_is_self_contained_with_ui_mask_at_299px(self):
        self.assertEqual(visual_qa.MOBILE_SAFE_BOUNDARY_PX, 299)
        self.assertEqual(visual_qa.MOBILE_WIDTH_PX, 360)
        img = self._save(self._watercolor(3), "cut_01.png")
        html_path = visual_qa.build_local_360px_lightbox_html(
            [{"path": img, "label": "cut_01 <invented>", "ok": True, "metrics": {"tenengrad_z": -0.4}},
             {"path": img, "label": "cut_02", "ok": False}, {"path": img, "ok": None}], self.tmp / "qa" / "box.html")
        html = html_path.read_text(encoding="utf-8")
        for needle in ("width:360px", "left:299px", 'width="360"', "data:image/png;base64,", "mask-on", "1:1 native",
                       "&lt;invented&gt;", "PASS", "FAIL", "UNJUDGED"):
            self.assertIn(needle, html)
        self.assertIn("width:61px", html)
        self.assertNotIn("<invented>", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        linked = visual_qa.build_local_360px_lightbox_html([img], self.tmp / "qa" / "linked.html", embed=False)
        self.assertIn('src="../cut_01.png"', linked.read_text(encoding="utf-8"))

    def test_right_17_percent_safe_zone_warns_on_busy_card_edge(self):
        import numpy as np

        rng = np.random.default_rng(1)
        calm = np.full((self.H, self.W, 3), 160, dtype=np.uint8)
        busy = calm.copy()
        busy[:, int(self.W * 0.83):] = rng.integers(0, 255, (self.H, self.W - int(self.W * 0.83), 3), dtype=np.uint8)
        calm_res = visual_qa.inspect_image(self._save(calm, "calm.png"), kind="card")
        busy_res = visual_qa.inspect_image(self._save(busy, "busy.png"), kind="card")
        self.assertLess(calm_res["metrics"]["right17_edge"], visual_qa.RIGHT17_EDGE_MAX)
        self.assertGreater(busy_res["metrics"]["right17_edge"], visual_qa.RIGHT17_EDGE_MAX)
        self.assertIn("우측 17%", " ".join(busy_res["warnings"]))
        self.assertTrue(busy_res["ok"], "a busy safe zone is a warning, not an error")

    def test_caliper_crops_are_deterministic_native_crops(self):
        import numpy as np
        from PIL import Image

        path = self._save(self._watercolor(2), "frame.png")
        first = visual_qa.caliper_crops(path, self.tmp / "crops_a")
        second = visual_qa.caliper_crops(path, self.tmp / "crops_b")
        names = [p.name for p in first]
        self.assertEqual(names, [p.name for p in second])
        self.assertEqual(names[:2], ["mobile_360.png", "ui_right17.png"])
        self.assertEqual(sorted(n for n in names if n.startswith("tile_")),
                         ["tile_r0c0.png", "tile_r0c1.png", "tile_r1c0.png", "tile_r1c1.png"])
        for a, b in zip(first, second):
            self.assertEqual(rig.sha256_file(a), rig.sha256_file(b))
        with Image.open(first[0]) as mobile:
            self.assertEqual(mobile.size, (360, round(self.H * 360 / self.W)))
        with Image.open(first[1]) as strip:
            self.assertEqual(strip.size, (self.W - int(self.W * 0.83), self.H))
        source = np.asarray(Image.open(path).convert("RGB"))
        with Image.open(self.tmp / "crops_a" / "tile_r0c0.png") as tile:
            tile_arr = np.asarray(tile.convert("RGB"))
        self.assertTrue((tile_arr == source[:tile_arr.shape[0], :tile_arr.shape[1]]).all(), "tiles keep native pixels")
        with Image.open(self.tmp / "crops_a" / "tile_r1c1.png") as tile:
            self.assertLessEqual(tile.width, self.W)
        big = self._save(np.zeros((1600, 2400, 3), dtype=np.uint8), "big.png")
        for crop in visual_qa.caliper_crops(big, self.tmp / "crops_big"):
            with Image.open(crop) as image:
                self.assertLessEqual(max(image.size), visual_qa.CALIPER_LONG_EDGE_MAX)

    def test_judge_bundle_contains_caliper_crops_rubric_and_contract(self):
        path = self._save(self._watercolor(4), "cand.png")
        rubric, _ = gate.load_rubric("visual")
        (self.tmp / "bundle").mkdir()
        bundle = gate.build_bundle(self.tmp / "bundle", "visual", path.read_bytes(), {"acceptance": ["one figure"]}, rubric)
        self.assertEqual(bundle.crops[0].name, "mobile_360.png")
        self.assertTrue(all(p.is_file() and p.parent.name == "crops" for p in bundle.crops))
        self.assertTrue((bundle.root / "rubric.json").is_file())
        shipped = json.loads((bundle.root / "rubric.json").read_text(encoding="utf-8"))
        self.assertIn("HAND_ANATOMY", shipped["blocker_categories"])
        self.assertEqual(json.loads((bundle.root / "contract.json").read_text(encoding="utf-8")), {"acceptance": ["one figure"]})
        self.assertRegex(bundle.manifest_sha256, r"^[0-9a-f]{64}$")

    def test_gate_1a_one_call_pass_pending_and_fail(self):
        baseline = self._baseline(self._watercolor, "wc")
        cut = self._save(self._watercolor(101), "cut_07.png")
        boxes = {"face_bbox": FACE, "hand_bboxes": [[60, 100, 95, 140]], "shoulder_width_px": 64, "limb_lengths_px": [80, 60]}
        verdict = {"cut_id": "cut_07", "verdict": "PASS", "summary": "checked at 1:1", "blockers": [], "minors": [],
                   "author": "owner"}
        passed = visual_qa.run_gate_1a(cut, kind="card", baseline=baseline, anatomy=boxes, holistic=verdict)
        self.assertTrue(passed["ok"], passed)
        self.assertEqual(passed["gate_1a"]["status"], "pass")
        self.assertNotIn("gate1a", passed)
        self.assertNotIn("force_keep", json.dumps(passed))
        for key in ("relative", "anatomy", "holistic", "metrics"):
            self.assertIn(key, passed)
        for key in ("right17_edge", "dark_clip_pct", "sharpness", "tenengrad"):
            self.assertIn(key, passed["metrics"])
        self.assertIn("flat_noise", passed["relative"]["metrics"])

        agent_written = visual_qa.run_gate_1a(cut, kind="card", baseline=baseline, anatomy=boxes,
                                              holistic={**verdict, "author": "agent"})
        self.assertEqual((agent_written["gate_1a"]["status"], agent_written["holistic"]["status"]),
                         ("pending", "owner_review"))
        self.assertIn("judge run", agent_written["holistic"]["next_command"])
        import hashlib

        report = {"provenance": "gate-spawned", "verdict": "PASS", "blockers": [], "minors": [],
                  "summaries": ["clean"], "submission_sha256": hashlib.sha256(cut.read_bytes()).hexdigest()}
        judged = visual_qa.run_gate_1a(cut, kind="card", baseline=baseline, anatomy=boxes, holistic=report)
        self.assertEqual(judged["gate_1a"]["status"], "pass", judged)
        stale = visual_qa.run_gate_1a(cut, kind="card", baseline=baseline, anatomy=boxes,
                                      holistic={**report, "submission_sha256": "0" * 64})
        self.assertEqual(stale["gate_1a"]["status"], "fail")

        pending = visual_qa.run_gate_1a(cut, kind="card")
        self.assertFalse(pending["ok"])
        self.assertEqual(pending["gate_1a"]["status"], "pending")
        self.assertEqual(len(pending["gate_1a"]["pending"]), 3)
        self.assertEqual(pending["holistic"]["status"], "pending")
        self.assertIn("HAND_ANATOMY", pending["holistic"]["blocker_categories"])
        self.assertEqual(pending["holistic"]["required_fields"], ["cut_id", "verdict", "summary", "blockers", "minors"])
        pending_profile = visual_qa.run_gate_1a(cut, kind="card", baseline=rig.read_resource_json(
            "profiles", "templates", "anima_base_clean.json"), anatomy={"hand_bboxes": []}, holistic=verdict)
        self.assertEqual(pending_profile["gate_1a"]["status"], "pending")
        self.assertIn("baseline pending", pending_profile["gate_1a"]["pending"][0])

        failed = visual_qa.run_gate_1a(cut, kind="card", baseline=baseline,
                                       anatomy={"face_bbox": FACE, "hand_bboxes": [[60, 100, 70, 110]]}, holistic=verdict)
        self.assertEqual(failed["gate_1a"]["status"], "fail")
        self.assertFalse(failed["ok"])
        strict = visual_qa.run_gate_1a(cut, kind="card", baseline=baseline, holistic=verdict, strict=True,
                                       anatomy={"face_bbox": FACE, "hand_bboxes": [[40, 90, 115, 165]]})
        self.assertEqual(strict["gate_1a"]["status"], "fail")
        with self.assertRaises(ValueError):
            visual_qa.run_gate_1a(self.tmp / "absent.png")

    def test_cli_gate_1a_exit_codes_lightbox_and_report_file(self):
        baseline = self._baseline(self._watercolor, "wc")
        (self.tmp / "profile.json").write_text(json.dumps(baseline), encoding="utf-8")
        cut = self._save(self._watercolor(101), "cut_07.png")
        out = self.tmp / "report.json"
        code, report = self.run_cli_json("scene", "qa", "--image", str(cut), "--kind", "card", "--gate-1a",
                                         "--relative-baseline", str(self.tmp / "profile.json"), "--out", str(out))
        self.assertEqual(code, visual_qa.GATE_1A_EXIT_PENDING)
        self.assertEqual(report["gate_1a"]["status"], "pending")
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), report)
        html = (self.tmp / "qa" / "cut_07_gate_1a_360.html").read_text(encoding="utf-8")
        self.assertIn("left:299px", html)
        self.assertIn("UNJUDGED", html)
        (self.tmp / "boxes.json").write_text(json.dumps({"face_bbox": FACE, "hand_bboxes": []}), encoding="utf-8")
        (self.tmp / "judge.json").write_text(json.dumps(
            {"cut_id": "cut_07", "verdict": "PASS", "summary": "ok", "blockers": [], "minors": [], "author": "owner"}),
            encoding="utf-8")
        code, report = self.run_cli_json("scene", "qa", "--image", str(cut), "--kind", "card", "--gate-1a",
                                         "--relative-baseline", str(self.tmp / "profile.json"),
                                         "--anatomy-boxes", str(self.tmp / "boxes.json"),
                                         "--holistic-verdict", str(self.tmp / "judge.json"))
        self.assertEqual((code, report["gate_1a"]["status"]), (0, "pass"))
        self.assertIn("PASS", (self.tmp / "qa" / "cut_07_gate_1a_360.html").read_text(encoding="utf-8"))
        (self.tmp / "bad.json").write_text(json.dumps({"hand_bboxes": "x"}), encoding="utf-8")
        code, _ = self.run_cli_json("scene", "qa", "--image", str(cut), "--gate-1a", "--anatomy-boxes", str(self.tmp / "bad.json"))
        self.assertEqual(code, 2)

    def test_cli_calibrate_prints_baseline(self):
        paths = [str(self._save(self._watercolor(s), f"s0_{s}.png")) for s in range(3)]
        code, report = self.run_cli_json("scene", "qa", "--calibrate", *paths)
        self.assertEqual(code, 0)
        self.assertEqual(report["baseline"]["n_samples"], 3)

    def test_fixed_gate_and_style_reference(self):
        from PIL import Image

        lossy = self.tmp / "lossy_2k.webp"

        Image.new("RGB", (2208, 1472), (30, 50, 90)).save(lossy, format="WEBP", quality=92)
        bad = visual_qa.inspect_image(lossy, kind="cut", geometry_only=True, fixed_gate=True)
        self.assertEqual(bad["metrics"]["chunk"], "VP8")
        self.assertIn("VP8L", "\n".join(bad["errors"]))
        lossless = self.tmp / "lossless_2k.webp"
        Image.new("RGB", (2208, 1472), (30, 50, 90)).save(lossless, format="WEBP", lossless=True)
        ok = visual_qa.inspect_image(lossless, kind="cut", geometry_only=True, fixed_gate=True)
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(ok["metrics"]["chunk"], "VP8L")
        anchor = self._save(self._watercolor(1), "anchor.png")
        same = visual_qa.inspect_image(anchor, kind="card", style_ref=anchor)
        self.assertEqual(same["metrics"]["style_consistency"]["lab_hist_cosine"], 1.0)
        shifted = visual_qa.inspect_image(self._save(255 - self._watercolor(1), "shift.png"), kind="card", style_ref=anchor)
        self.assertTrue(any("화풍" in w or "deltaE" in w for w in shifted["warnings"]))

    def test_batch_pixel_receipt_sheets_and_age_review(self):
        root = self.tmp / "batch"
        root.mkdir()
        for name in ("cut_a", "cut_b"):
            self._save(self._watercolor(9), f"batch/{name}.png")
        plan = {"spec_hash": "b" * 64, "assets": [
            {"asset_id": "cut_a", "kind": "card", "safety": "safe_alluring", "hand_bboxes": [[10, 10, 60, 60]]},
            {"asset_id": "cut_b", "kind": "card"}]}
        first = visual_qa.inspect_batch(root, plan)
        self.assertTrue(first["pixel_qa"])
        self.assertEqual(first["body_sheets"], ["body_sheet_01.jpg"])
        self.assertEqual(first["detail_sheets"], ["detail_sheet_01.jpg"])
        self.assertEqual(first["hand_detail_sheets"], ["hand_detail_sheet_01.jpg"])
        self.assertEqual(first["results"]["cut_a"]["age_review"], "pending")
        self.assertNotIn("age_review", first["results"]["cut_b"])
        receipt_path = root / "qa" / "reroll_queue.json"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        receipt["queue"][0]["age_review"] = "ok"
        receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        self.assertEqual(visual_qa.inspect_batch(root, plan)["results"]["cut_a"]["age_review"], "ok")
        plan_changed = {**plan, "spec_hash": "c" * 64}
        self.assertEqual(visual_qa.inspect_batch(root, plan_changed)["results"]["cut_a"]["age_review"], "pending")

    def test_scene_qa_batch_cli_writes_lightbox(self):
        root = self.tmp / "batch"
        root.mkdir()
        self._save(self._watercolor(9), "batch/cut_a.png")
        (self.tmp / "plan.json").write_text(json.dumps(
            {"spec_hash": "d" * 64, "assets": [{"asset_id": "cut_a", "kind": "card"}]}), encoding="utf-8")
        box = self.tmp / "box.html"
        code, report = self.run_cli_json("scene", "qa", "--batch-dir", str(root), "--plan", str(self.tmp / "plan.json"),
                                         "--lightbox-out", str(box))
        self.assertEqual(code, 0, report)
        self.assertEqual(report["lightbox_html"], str(box))
        self.assertIn("cut_a", box.read_text(encoding="utf-8"))

    def test_lint_prompt_warns_and_errors_on_weight_saturation(self):
        from misen import prompt_canon

        base_kw = dict(safety="safe_clothed", costume="navy jacket, skirt", bg="modern office room, cool daylight",
                       pose="waist-up portrait")
        ok_res = prompt_canon.lint_prompt(
            character="1girl, adult 26yo korean woman, (black hair:1.25), (gray eyes:1.25), sharp white catchlights",
            **base_kw,
        )
        self.assertTrue(ok_res["ok"], ok_res)
        self.assertFalse(any("가중치" in w for w in ok_res["warnings"]), ok_res["warnings"])

        high_res = prompt_canon.lint_prompt(
            character="1girl, adult 26yo korean woman, (black hair:1.45), sharp white catchlights",
            **base_kw,
        )
        self.assertTrue(high_res["ok"], high_res)
        self.assertTrue(any("1.35" in w for w in high_res["warnings"]), high_res["warnings"])

        stack_res = prompt_canon.lint_prompt(
            character="1girl, adult 26yo korean woman, (a:1.25), (b:1.25), (c:1.25), (d:1.25), sharp white catchlights",
            **base_kw,
        )
        self.assertTrue(stack_res["ok"], stack_res)
        self.assertTrue(any("중첩" in w for w in stack_res["warnings"]), stack_res["warnings"])

        err_res = prompt_canon.lint_prompt(
            character="1girl, adult 26yo korean woman, (black hair:2.10), sharp white catchlights",
            **base_kw,
        )
        self.assertFalse(err_res["ok"], err_res)
        self.assertTrue(any("2.0" in e for e in err_res["errors"]), err_res["errors"])

    def test_inspect_batch_reports_batch_style_drift(self):
        import numpy as np

        root = self.tmp / "drift_batch"
        root.mkdir()
        flat = np.full((128, 192, 3), 120, dtype=np.uint8)
        yy, xx = np.indices((128, 192))
        busy = np.where(((xx // 4 + yy // 4) % 2) == 0, 235, 20).astype(np.uint8)
        busy_rgb = np.stack([busy, busy, busy], axis=-1)
        self._save(flat, "drift_batch/cut_flat.png")
        self._save(busy_rgb, "drift_batch/cut_busy.png")
        plan = {"spec_hash": "e" * 64, "assets": [
            {"asset_id": "cut_flat", "kind": "card"},
            {"asset_id": "cut_busy", "kind": "card"},
        ]}
        report = visual_qa.inspect_batch(root, plan)
        self.assertIn("batch_style_drift", report)
        drift = report["batch_style_drift"]
        self.assertEqual(drift["checked"], 2)
        self.assertGreater(drift["edge_spread_ratio"], 2.40)
        self.assertIn("min_centroid_cosine", drift)
        self.assertTrue(any("edge_spread_ratio" in w for w in report["warnings"]), report["warnings"])


@requires_visual
class Plane1Tests(SyntheticImages, MisenTestCase):
    """``misen.visual_qa.plane1`` as ``misen submit`` calls it."""

    def _profile_home(self, **baseline_changes) -> None:
        profile = copy.deepcopy(rig.read_resource_json("profiles", "templates", "anima_base_clean.json"))
        profile.update(profile_id="qa_family", template_ids=["QAF"], registry_template_keys=[], **baseline_changes)
        (self.misen_home / "rig.json").write_text(json.dumps({"schema": "misen_rig/1", "schema_version": "1.0"}),
                                                  encoding="utf-8")
        folder = self.misen_home / "profiles" / "templates"
        folder.mkdir(parents=True)
        (folder / "qa_family.json").write_text(json.dumps(profile), encoding="utf-8")

    def test_uncalibrated_template_and_missing_boxes_are_pending_but_not_a_failure(self):
        cut = self._save(self._watercolor(5), "cut.png")
        result = visual_qa.plane1(cut, {"image_kind": "card", "template_id": None})
        self.assertEqual(result["kind"], "visual")
        self.assertTrue(result["ok"], result)
        report = result["report"]
        self.assertEqual(report["gate_1a"]["status"], "pending")
        self.assertNotIn("holistic", report)
        self.assertEqual(len(report["gate_1a"]["pending"]), 2)
        self.assertEqual(visual_qa.plane1(cut, {"template_id": "ANIMA_BASE"})["report"]["relative"]["status"],
                         "pending_calibration")

    def test_calibrated_template_blocks_blur_and_ringing(self):
        import numpy as np
        from PIL import Image, ImageFilter

        calibrated = self._baseline(self._watercolor, "wc")["qa_calibration_baseline"]
        self._profile_home(qa_calibration_baseline=calibrated)
        contract = {"image_kind": "card", "template_id": "QAF"}
        good = visual_qa.plane1(self._save(self._watercolor(101), "good.png"), contract)
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["report"]["relative"]["status"], "judged")
        blurred = np.asarray(Image.fromarray(self._watercolor(101)).filter(ImageFilter.BoxBlur(3)))
        bad = visual_qa.plane1(self._save(blurred, "blur.png"), contract)
        self.assertFalse(bad["ok"])
        self.assertIn("blur vs Stage-0", " ".join(bad["report"]["errors"]))

    def test_contract_anatomy_boxes_and_bad_inputs(self):
        cut = self._save(self._watercolor(5), "cut.png")
        mini = visual_qa.plane1(cut, {"image_kind": "card", "anatomy_boxes": {"face_bbox": FACE, "hand_bboxes": [[60, 100, 70, 110]]}})
        self.assertFalse(mini["ok"])
        listed = visual_qa.plane1(cut, {"image_kind": "card", "anatomy_boxes": [
            {"face_bbox": FACE, "hand_bboxes": [[60, 100, 95, 140]]}, {"hand_bboxes": [[60, 110, 95, 150]]}]})
        self.assertTrue(listed["ok"], listed)
        self.assertEqual(len(listed["report"]["anatomy"]["metrics"]["hands"]), 2)
        self.assertEqual(visual_qa.plane1(cut, {"image_kind": "card", "anatomy_boxes": []})["report"]["gate_1a"]["status"], "pending")
        unsupported = visual_qa.plane1(cut, {"image_kind": "hologram"})
        self.assertFalse(unsupported["ok"])
        self.assertIn("image_kind", unsupported["report"]["errors"][0])
        unknown = visual_qa.plane1(cut, {"image_kind": "card", "template_id": "NO_SUCH_TEMPLATE"})
        self.assertFalse(unknown["ok"])
        wrong_ratio = visual_qa.plane1(cut, {"image_kind": "cover"})
        self.assertFalse(wrong_ratio["ok"])
        junk = self.tmp / "junk.png"
        junk.write_bytes(b"not an image")
        self.assertFalse(visual_qa.plane1(junk, {"image_kind": "card"})["ok"])
        self.assertFalse(visual_qa.plane1(self.tmp / "absent.png", {})["ok"])

    def test_strict_style_turns_warnings_into_failures(self):
        import numpy as np

        busy = np.full((self.H, self.W, 3), 160, dtype=np.uint8)
        busy[:, int(self.W * 0.83):] = np.random.default_rng(2).integers(0, 255, (self.H, self.W - int(self.W * 0.83), 3),
                                                                         dtype=np.uint8)
        path = self._save(busy, "busy.png")
        self.assertTrue(visual_qa.plane1(path, {"image_kind": "card"})["ok"])
        self.assertFalse(visual_qa.plane1(path, {"image_kind": "card", "strict_style": True})["ok"])

    def test_delivery_webp_rules_apply_to_frozen_masters(self):
        from PIL import Image

        lossy = self.tmp / "lossy.webp"
        Image.new("RGB", (300, 200), (30, 50, 90)).save(lossy, format="WEBP", quality=90)
        result = visual_qa.plane1(lossy, {"image_kind": "card"})
        self.assertFalse(result["ok"])
        self.assertIn("VP8L", " ".join(result["report"]["errors"]))
        lossless = self.tmp / "lossless.webp"
        Image.new("RGB", (300, 200), (30, 50, 90)).save(lossless, format="WEBP", lossless=True)
        self.assertTrue(visual_qa.plane1(lossless, {"image_kind": "card"})["ok"])

    def test_gate_run_plane1_dispatches_to_visual_qa(self):
        cut = self._save(self._watercolor(5), "cut.png")
        result = gate.run_plane1("visual", cut, {"image_kind": "card"})
        self.assertEqual((result["ok"], result["kind"]), (True, "visual"))
        json.dumps(result)


class PromptCanonTests(MisenTestCase):
    def test_dual_tokenizer_order_and_dedupe(self):
        result = prompt_canon.canonicalize_anima_prompt(
            "1girl, solo, masterpiece, newest, rain, rain, @someartist, Original Hero",
            "Rain falls on the platform behind her. A bag sits on the bench.", shot_kind="1p",
            character_tags=["Original Hero"])
        self.assertTrue(result["ok"], result)
        groups = result["groups"]
        self.assertEqual(groups["quality_meta"], ["masterpiece", "newest"])
        self.assertEqual(groups["count"], ["1girl", "solo"])
        self.assertEqual(groups["character"], ["original hero"])
        self.assertEqual(groups["artist"], ["@someartist"])
        self.assertEqual(groups["general"], ["rain"])
        self.assertTrue(any("duplicate tag dropped" in w for w in result["warnings"]))
        tags, prose = result["positive"].split("\n")
        self.assertEqual(tags, result["tags_line"])
        self.assertEqual(prose, result["prose"])
        self.assertEqual(result["budget"]["qwen_tokens"], 128)
        self.assertEqual(result["budget"]["t5_tokens"], 144)
        newline_form = prompt_canon.canonicalize_anima_prompt("1girl, rain\nA bench stands by the rail.")
        self.assertEqual(newline_form["prose"], "A bench stands by the rail.")

    def test_finger_bait_is_an_error_in_tags_and_prose(self):
        for text in ("five fingers", "perfect hands", "detailed fingers", "5 fingers"):
            with self.subTest(tag=text):
                result = prompt_canon.canonicalize_anima_prompt(f"1girl, {text}")
                self.assertFalse(result["ok"])
                self.assertIn("finger-count salience trap", result["errors"][0])
                self.assertNotIn(text, result["positive"])
        prose = prompt_canon.canonicalize_anima_prompt("1girl", "She holds the cup with five fingers.")
        self.assertFalse(prose["ok"])
        self.assertIn("prose contains a positive finger-count salience trap", prose["errors"])
        self.assertTrue(prompt_canon.finger_salience_error("perfect hands, solo"))
        self.assertEqual(prompt_canon.finger_salience_error("one hand rests on the rail"), "")
        negatives = prompt_canon.build_family_negatives(None)
        for guard in ("extra fingers", "fused fingers", "missing fingers"):
            self.assertIn(guard, negatives["negative_scene"])

    def test_camera_is_rewritten_to_the_viewer_unless_a_prop(self):
        result = prompt_canon.canonicalize_anima_prompt("1girl, looking at camera",
                                                        "She is facing the camera. Light falls camera-left. A lamp is close to camera.")
        self.assertIn("looking at viewer", result["groups"]["general"])
        self.assertNotIn("camera", result["positive"])
        self.assertIn("facing the viewer", result["prose"])
        self.assertIn("close to the viewpoint", result["prose"])
        self.assertIn("image left", result["prose"])
        self.assertTrue(result["camera_rewrites"])
        prop = prompt_canon.canonicalize_anima_prompt("1girl", "She lifts a vintage camera.")
        self.assertTrue(any("physical camera prop" in w for w in prop["warnings"]))
        kept = prompt_canon.canonicalize_anima_prompt("1girl", "She lifts a vintage camera.", allow_physical_camera_prop=True)
        self.assertIn("vintage camera", kept["prose"])

    def test_locked_character_prose_drops_appearance_and_style(self):
        result = prompt_canon.canonicalize_anima_prompt(
            "1girl", "Blonde hair frames her face, wearing a red coat, she stands by the window.")
        self.assertEqual(result["prose"], "She stands by the window.")
        reasons = {item["reason"] for item in result["stripped_prose"]}
        self.assertTrue({"hair color", "outfit re-description"} <= reasons)
        unlocked = prompt_canon.canonicalize_anima_prompt("1girl", "Blonde hair frames her face.", character_locked=False)
        self.assertIn("Blonde hair", unlocked["prose"])

    def test_shot_budgets_bound_tags_sentences_and_words(self):
        budgets = prompt_canon.SHOT_BUDGETS
        self.assertTrue(budgets["1p"]["prose_sentences"] < budgets["2p"]["prose_sentences"])
        self.assertTrue(budgets["empty_3d"]["qwen_tokens"] < budgets["1p"]["qwen_tokens"] < budgets["2p"]["qwen_tokens"])
        tags = ", ".join(f"tag{i}" for i in range(23))
        over = prompt_canon.canonicalize_anima_prompt(tags, shot_kind="1p")
        self.assertFalse(over["ok"])
        self.assertIn("23 general tags > 22", over["errors"][0])
        self.assertTrue(prompt_canon.canonicalize_anima_prompt(", ".join(f"tag{i}" for i in range(22)), shot_kind="1p")["ok"])
        self.assertTrue(prompt_canon.canonicalize_anima_prompt(tags, shot_kind="2p")["ok"])
        four = "One. Two. Three. Four."
        self.assertIn("4 prose sentences > 3", " ".join(prompt_canon.canonicalize_anima_prompt("1girl", four)["errors"]))
        self.assertTrue(prompt_canon.canonicalize_anima_prompt("1girl, 1boy", four, shot_kind="2p")["ok"])
        wordy = " ".join(["word"] * 49) + "."
        self.assertIn("49 prose words > 48", " ".join(prompt_canon.canonicalize_anima_prompt("1girl", wordy)["errors"]))
        with self.assertRaises(ValueError):
            prompt_canon.canonicalize_anima_prompt("1girl", shot_kind="3p")

    def test_empty_3d_requires_no_humans_and_forbids_people(self):
        empty = prompt_canon.canonicalize_anima_prompt("desk, lamp", shot_kind="empty_3d")
        self.assertTrue(empty["ok"], empty)
        self.assertEqual(empty["groups"]["count"], ["no humans"])
        people = prompt_canon.canonicalize_anima_prompt("1girl, desk", shot_kind="empty_3d")
        self.assertFalse(people["ok"])
        wrong = prompt_canon.canonicalize_anima_prompt("no humans, desk", shot_kind="1p")
        self.assertIn("'no humans' conflicts with shot_kind=1p", wrong["errors"])
        multi = prompt_canon.canonicalize_anima_prompt("2girls, desk", shot_kind="1p")
        self.assertTrue(any("multi-person" in w for w in multi["warnings"]))

    def test_weights_clamp_or_error_by_policy(self):
        clamped = prompt_canon.canonicalize_anima_prompt("1girl, (rain:5.0)")
        self.assertTrue(clamped["ok"], clamped)
        self.assertEqual(clamped["weights"][0]["weight"], prompt_canon.WEIGHT_HARD_MAX)
        self.assertTrue(any("clamped" in w for w in clamped["warnings"]))
        self.assertFalse(prompt_canon.canonicalize_anima_prompt("1girl, (rain:5.0)", weight_policy="error")["ok"])
        self.assertFalse(prompt_canon.canonicalize_anima_prompt("1girl, (rain:0)")["ok"])
        mild = prompt_canon.canonicalize_anima_prompt("1girl, (rain:1.5)")
        self.assertTrue(mild["ok"], mild)
        self.assertTrue(any("rain" in w for w in mild["warnings"]))
        self.assertEqual(mild["weights"][0]["tag"], "rain")
        strict = prompt_canon.canonicalize_anima_prompt("1girl, (rain:2.5)", weight_policy="error")
        self.assertFalse(strict["ok"])

    def test_family_negatives_split_scene_and_quality(self):
        base = prompt_canon.build_family_negatives(None, "crowd", shot_kind="empty_3d")
        self.assertIn("watermark", base["negative_scene"])
        self.assertIn("crowd", base["negative_scene"])
        self.assertIn("1girl", base["negative_scene"])
        self.assertIn("worst quality", base["quality_neg"])
        self.assertNotIn("worst quality", base["negative_scene"])
        self.assertEqual(base["combined_negative"].count("watermark"), 1)
        noir = anima_profile(dark_clip_policy="chiaroscuro_exempt_relative_zscore")
        noir["negative_prompt_split"]["negative_scene"] = [*noir["negative_prompt_split"]["negative_scene"], "dark, black crush"]
        split = prompt_canon.build_family_negatives(noir)
        self.assertNotIn("black crush", split["combined_negative"])
        self.assertEqual(split["removed_for_chiaroscuro"], ["dark, black crush"])

    def test_two_axis_licence_classification(self):
        classify = prompt_canon.classify_asset_license
        self.assertEqual(classify({"license": "MIT"})[0], "commercial_ok")
        self.assertEqual(classify({"license": "CC-BY-NC-4.0"})[0], "explicit_non_commercial")
        self.assertEqual(classify({"license": "Custom"})[0], "unrecorded")
        self.assertEqual(classify({})[0], "unrecorded")
        self.assertEqual(classify({"allowCommercialUse": ["Image", "Rent"]})[0], "commercial_ok")
        self.assertEqual(classify({"allowCommercialUse": ["Rent"]})[0], "explicit_non_commercial")
        weights_nc_output_ok = {"weights_license": "Vendor Non-Commercial License", "output_commercial_allowed": True}
        self.assertEqual(classify(weights_nc_output_ok)[0], "commercial_ok", "the output axis decides before the weights licence")
        self.assertEqual(classify({"license": "MIT", "output_commercial_allowed": False})[0], "explicit_non_commercial")
        self.assertEqual(classify({"license": "MIT", "explicit_non_commercial": True})[0], "explicit_non_commercial")

    def test_release_track_audit_uses_two_axes_and_blocks_hunyuan(self):
        policy = rig.rights_policy()
        profile = anima_profile()
        self.assertTrue(profile["rights_audit"]["output_commercial_allowed"])
        self.assertFalse(profile["rights_audit"]["redistribution_allowed"])
        audit = prompt_canon.audit_release_track("track_a_public_growth", profile=profile, policy=policy)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["license_axes"]["output_commercial_allowed"], True)
        self.assertEqual(audit["license_axes"]["redistribution_allowed"], False)
        self.assertIn("Non-Commercial", audit["license_axes"]["weights_license"])
        output_blocked = anima_profile()
        output_blocked["rights_audit"]["output_commercial_allowed"] = False
        blocked = prompt_canon.audit_release_track("external_novel_webtoon", profile=output_blocked, policy=policy)
        self.assertFalse(blocked["ok"])
        self.assertIn("explicit non-commercial", " ".join(blocked["errors"]))
        unknown_output = anima_profile()
        unknown_output["rights_audit"]["output_commercial_allowed"] = None
        unrecorded = prompt_canon.audit_release_track("track_a_public_growth", profile=unknown_output, policy=policy)
        self.assertFalse(unrecorded["ok"], "an unrecorded output axis blocks under the strict Ring 0 policy")
        self.assertIn("license unrecorded", unrecorded["errors"][0])
        manifest = [{"name": "style_a.safetensors", "kind": "lora", "license": "CC-BY-NC-4.0"},
                    {"name": "font_a.ttf", "license": "ofl-1.1"},
                    {"name": "mystery.safetensors", "kind": "lora"}]
        external = prompt_canon.audit_release_track("external_novel_webtoon", asset_manifest=manifest, policy=policy)
        self.assertFalse(external["ok"])
        self.assertEqual(len(external["errors"]), 2)
        self.assertTrue(any("style_a.safetensors" in e and "non-commercial" in e for e in external["errors"]))
        self.assertTrue(any("mystery.safetensors" in e and "unrecorded" in e for e in external["errors"]))
        self.assertFalse(any("font_a.ttf" in e for e in external["errors"]))
        hunyuan = prompt_canon.audit_release_track("track_a_public_growth", policy=policy,
                                                   asset_manifest=[{"name": "Hunyuan3D-2.1 mesh", "license": "MIT"}])
        self.assertFalse(hunyuan["ok"])
        self.assertIn(prompt_canon.KR_EXCLUSION_MESSAGE, hunyuan["errors"][0])
        unknown_track = prompt_canon.audit_release_track("nowhere", policy=policy)
        self.assertFalse(unknown_track["ok"])

    def test_ring_one_policy_relaxes_only_what_the_operator_overrides(self):
        self.use_rig_fixture()
        policy = rig.rights_policy()
        self.assertEqual(len(policy["_layers"]), 2)
        manifest = [{"name": "style_a.safetensors", "kind": "lora", "license": "CC-BY-NC-4.0"},
                    {"name": "mystery.safetensors", "kind": "lora"}]
        track_a = prompt_canon.audit_release_track("track_a_public_growth", asset_manifest=manifest, policy=policy)
        self.assertTrue(track_a["ok"], track_a)
        self.assertEqual(len(track_a["unrecorded_allowed_assets"]), 1)
        external = prompt_canon.audit_release_track("external_novel_webtoon", asset_manifest=manifest, policy=policy)
        self.assertFalse(external["ok"], "a non-commercial weight stays blocked on the external track")
        hunyuan = prompt_canon.audit_release_track("track_a_public_growth", policy=policy,
                                                   asset_manifest=[{"name": "hunyuan3d mesh", "license": "MIT"}])
        self.assertFalse(hunyuan["ok"], "no policy key relaxes the Hunyuan3D exclusion")

    def test_kr_exclusion_covers_name_variants(self):
        for value in ("Hunyuan3D-2.1", "hunyuan 3d", "HUNYUAN_3D_v2", "Hunyuan－3D", "Ｈunyuan3D"):
            with self.subTest(value=value):
                self.assertTrue(prompt_canon.is_kr_excluded(value))
                with self.assertRaises(PermissionError) as raised:
                    prompt_canon.assert_not_kr_excluded("ok", value)
                self.assertEqual(str(raised.exception), prompt_canon.KR_EXCLUSION_MESSAGE)
        self.assertFalse(prompt_canon.is_kr_excluded("TRELLIS.2", "CC0 mesh", None))
        prompt_canon.assert_not_kr_excluded("TRELLIS.2")

    def test_profile_validation_and_scene_commands(self):
        for name in ("anima_base_clean", "sdxl_base_clean"):
            profile = rig.read_resource_json("profiles", "templates", f"{name}.json")
            self.assertEqual(prompt_canon.validate_profile(profile), [], name)
        broken = anima_profile()
        del broken["negative_prompt_split"]
        self.assertTrue(prompt_canon.validate_profile(broken))
        code, report = self.run_cli_json("scene", "canon", "--tags", "1girl, five fingers")
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])
        code, report = self.run_cli_json("scene", "canon", "--tags", "1girl, rain", "--prose", "She waits.", "--negatives")
        self.assertEqual(code, 0, report)
        self.assertIn("negatives", json.dumps(report))


class StudioGuardTests(MisenTestCase):
    """The seven Anima custom-node conflict guards and the production decode lock."""

    def guard(self, cfg: dict, *, profile: dict | None = None, **kwargs) -> dict:
        kwargs.setdefault("models_root", self.tmp / "models")
        return studio_graph.validate_and_guard_anima_graph(cfg, profile or anima_profile(), **kwargs)

    def violated(self, result: dict, guard: int) -> list[dict]:
        return [v for v in result["violations"] if v["guard"] == guard]

    def test_guard_1_nag_cannot_share_a_graph_with_ref_adapter(self):
        cfg = {"nag": {"enabled": True}, "ref_adapter": {"enabled": True}, "chain": ["ref_adapter"]}
        result = self.guard(cfg)
        self.assertTrue(result["ok"])
        self.assertEqual(result["guards"]["1"], "fixed")
        self.assertFalse(result["cfg"]["nag"]["enabled"])
        self.assertTrue(result["cfg"]["ref_adapter"]["enabled"])
        with self.assertRaises(studio_graph.GraphConflictError) as raised:
            self.guard(cfg, strict=True)
        self.assertIn("guard 1", str(raised.exception))
        alone = self.guard({"nag": {"enabled": True}})
        self.assertEqual(alone["violations"], [])

    def test_guard_2_ref_guidance_above_one_clamps_ref_end_and_protects_pixel_tail(self):
        result = self.guard({"ref_adapter": {"enabled": True, "ref_guidance": 1.5, "ref_end": 1.0}})
        self.assertEqual(result["cfg"]["ref_adapter"]["ref_end"], 0.6)
        self.assertEqual(self.violated(result, 2)[0]["fixed"], True)
        within = self.guard({"ref_adapter": {"enabled": True, "ref_guidance": 1.5, "ref_end": 0.5}})
        self.assertEqual(within["violations"], [])
        default = self.guard({"ref_adapter": {"enabled": True}, "shot_kind": "1p"})
        self.assertEqual(default["cfg"]["ref_adapter"]["ref_guidance"], 1.0)
        tail = self.guard({"ref_adapter": {"enabled": True, "ref_guidance": 1.5, "ref_end": 0.5},
                           "pixel_decoder": {"enabled": True, "unskipped_final_steps": 0}}, allow_candidates=True)
        self.assertEqual(tail["cfg"]["pixel_decoder"]["unskipped_final_steps"], 2)
        with self.assertRaises(studio_graph.GraphConflictError):
            self.guard({"ref_adapter": {"enabled": True, "ref_guidance": 2.0, "ref_end": 0.9}}, strict=True)

    def test_guard_3_mod_guidance_off_under_ref_adapter_or_profile(self):
        profile = anima_profile()
        profile["conflict_guards"]["mod_w_profile"] = "step_i14"
        under_ref = self.guard({"mod_guidance": {"enabled": True, "profile": "step_i14"},
                                "ref_adapter": {"enabled": True}}, profile=profile)
        self.assertEqual(under_ref["cfg"]["mod_guidance"], {"enabled": False, "profile": "off"})
        self.assertEqual(self.violated(under_ref, 3)[0]["fixed"], True)
        pure = self.guard({"mod_guidance": {"enabled": True, "profile": "step_i14"}}, profile=profile)
        self.assertEqual(pure["cfg"]["mod_guidance"]["profile"], "step_i8_skip27")
        off_profile = self.guard({"mod_guidance": {"enabled": True, "profile": "step_i8_skip27"}})
        self.assertFalse(off_profile["cfg"]["mod_guidance"]["enabled"])
        disabled = self.guard({"mod_guidance": {"enabled": False}})
        self.assertEqual(disabled["violations"], [])

    def test_guard_4_pixel_decoder_forbids_multi_region_conditioning(self):
        cfg = {"pixel_decoder": {"enabled": True, "unskipped_final_steps": 2}, "conditioning_areas": 2,
               "chain": ["pixel_decode"]}
        result = self.guard(cfg, allow_candidates=True)
        self.assertEqual(self.violated(result, 4)[0]["fixed"], True)
        self.assertFalse(result["cfg"]["pixel_decoder"]["enabled"])
        self.assertEqual(result["cfg"]["decode"], studio_graph.PRODUCTION_DECODE)
        self.assertEqual(result["cfg"]["chain"], [])
        single = self.guard({**cfg, "conditioning_areas": 1}, allow_candidates=True)
        self.assertEqual(self.violated(single, 4), [])
        self.assertTrue(single["cfg"]["pixel_decoder"]["enabled"])

    def test_guard_5_wrapper_chain_lllite_and_spectrum_settings(self):
        cfg = {"chain": ["spectrum", "model", "anima_lllite", "ref_adapter"],
               "anima_lllite": {"enabled": True, "model": "other.safetensors", "end_percent": 0.9, "preserve_wrapper": False},
               "ref_adapter": {"enabled": True},
               "spectrum": {"enabled": True, "easycache": True, "smc_cfg_scale": 0.5}}
        result = self.guard(cfg)
        self.assertEqual(result["cfg"]["chain"], ["model", "ref_adapter", "anima_lllite", "spectrum"])
        self.assertEqual(result["cfg"]["anima_lllite"]["end_percent"], 0.45)
        self.assertIs(result["cfg"]["anima_lllite"]["preserve_wrapper"], True)
        self.assertIs(result["cfg"]["spectrum"]["easycache"], False)
        self.assertEqual(result["cfg"]["spectrum"]["smc_cfg_scale"], 0.2)
        self.assertEqual(len(self.violated(result, 5)), 5)
        self.assertTrue(all(v["fixed"] for v in self.violated(result, 5)))
        ordered = self.guard({"chain": ["model", "ref_adapter", "anima_lllite"], "ref_adapter": {"enabled": True},
                              "anima_lllite": {"enabled": True, "model": "x", "end_percent": 0.4, "preserve_wrapper": True}})
        self.assertEqual(self.violated(ordered, 5), [])

    def test_guard_6_pose_weight_must_resolve_and_gpu_must_be_free(self):
        cfg = {"anima_lllite": {"enabled": True, "model": studio_graph.LLLITE_3DPOSE, "end_percent": 0.4,
                                "preserve_wrapper": True}}
        clear = lambda: {"processes": [], "compute_apps": []}
        missing = self.guard(cfg, vram_probe=clear)
        self.assertFalse(missing["ok"])
        self.assertIn("not found", self.violated(missing, 6)[0]["message"])
        weight = self.tmp / "models" / "controlnet" / studio_graph.LLLITE_3DPOSE
        weight.parent.mkdir(parents=True)
        weight.write_bytes(b"w")
        found = self.guard(cfg, vram_probe=clear)
        self.assertTrue(found["ok"], found)
        self.assertEqual(Path(found["cfg"]["anima_lllite"]["resolved_path"]), weight)
        busy = self.guard(cfg, vram_probe=lambda: {"processes": ["Blender.exe"], "compute_apps": []})
        self.assertFalse(busy["ok"])
        self.assertIn("VRAM lock busy", self.violated(busy, 6)[0]["message"])
        two_pythons = self.guard(cfg, vram_probe=lambda: {"processes": [], "compute_apps": [
            ("1", "python.exe", "1 MiB"), ("2", "python.exe", "1 MiB")]})
        self.assertFalse(two_pythons["ok"])
        with self.assertRaises(studio_graph.GraphConflictError):
            self.guard(cfg, vram_probe=clear, models_root=self.tmp / "empty", strict=True)

    def test_guard_7_only_verified_capabilities_attach(self):
        ring0 = rig.read_resource_json("profiles", "templates", "anima_base_clean.json")
        cfg = {"nag": {"enabled": True}, "ref_adapter": {"enabled": True}, "spectrum": {"enabled": True},
               "chain": ["ref_adapter", "spectrum"]}
        result = self.guard(cfg, profile=ring0)
        detached = [v["message"] for v in self.violated(result, 7)]
        self.assertEqual(len(detached), 3)
        for component in ("nag", "ref_adapter", "spectrum"):
            self.assertFalse(result["cfg"][component]["enabled"])
            self.assertTrue(any(component in m for m in detached))
        self.assertEqual(result["cfg"]["chain"], [])
        verified = self.guard({"nag": {"enabled": True}})
        self.assertEqual(self.violated(verified, 7), [])

    def test_vae_lanczos_is_the_production_decode(self):
        self.assertEqual(studio_graph.PRODUCTION_DECODE, "vae_lanczos_2k")
        pixel = {"pixel_decoder": {"enabled": True, "unskipped_final_steps": 2}, "chain": ["pixel_decode"]}
        production = self.guard(pixel)
        self.assertEqual(production["production_lock"], {"decode": "vae_lanczos_2k", "canonical": True, "mode": "production"})
        self.assertFalse(production["cfg"]["pixel_decoder"]["enabled"])
        self.assertEqual(self.violated(production, 7)[0]["fixed"], True)
        strict = self.guard(pixel, strict=True)
        self.assertTrue(strict["ok"], "the decode lock repairs instead of raising even in strict mode")
        calibration = self.guard(pixel, allow_candidates=True)
        self.assertEqual(calibration["production_lock"]["mode"], "stage0_calibration")
        self.assertTrue(calibration["cfg"]["pixel_decoder"]["enabled"])
        unverified = self.guard(pixel, profile=anima_profile(verified_capabilities=["anima_dual_prompt"]), allow_candidates=True)
        self.assertEqual(unverified["cfg"]["decode"], "vae_lanczos_2k")
        self.assertFalse(unverified["cfg"]["pixel_decoder"]["enabled"])

    def test_graph_mode_replaces_pixel_decode_with_vae_decode_and_lanczos_2x(self):
        graph = {
            "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "base.safetensors"}},
            "sampler": {"class_type": "KSampler", "inputs": {"model": ["ckpt", 0]}},
            "decode": {"class_type": "AnimaPixelDecode", "inputs": {"samples": ["sampler", 0], "vae": ["ckpt", 2]}},
            "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0]}},
        }
        result = self.guard(graph)
        fixed = result["graph"]
        self.assertEqual(fixed["decode"]["class_type"], "VAEDecode")
        self.assertEqual(fixed["decode_lanczos2k"]["class_type"], "ImageScaleBy")
        self.assertEqual(fixed["decode_lanczos2k"]["inputs"]["upscale_method"], "lanczos")
        self.assertEqual(fixed["decode_lanczos2k"]["inputs"]["scale_by"], 2.0)
        self.assertEqual(fixed["save"]["inputs"]["images"], ["decode_lanczos2k", 0])
        self.assertEqual(graph["decode"]["class_type"], "AnimaPixelDecode", "the input graph is not mutated")
        self.assertTrue(result["ok"])

    def test_graph_mode_reorders_wrapper_chain_and_clamps_lllite(self):
        graph = {
            "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": "base.safetensors"}},
            "lllite": {"class_type": "AnimaLLLiteApply", "inputs": {"model": ["unet", 0], "lllite_name": "other.safetensors",
                                                                    "end_percent": 0.9, "preserve_wrapper": True}},
            "ref": {"class_type": "AnimaRefAdapter", "inputs": {"model": ["lllite", 0], "ref_guidance": 1.0}},
            "sampler": {"class_type": "KSampler", "inputs": {"model": ["ref", 0]}},
        }
        result = self.guard(graph)
        fixed = result["graph"]
        self.assertEqual(fixed["ref"]["inputs"]["model"], ["unet", 0])
        self.assertEqual(fixed["lllite"]["inputs"]["model"], ["ref", 0])
        self.assertEqual(fixed["sampler"]["inputs"]["model"], ["lllite", 0])
        self.assertEqual(fixed["lllite"]["inputs"]["end_percent"], 0.45)
        self.assertEqual(result["cfg"]["chain"], ["model", "ref_adapter", "anima_lllite"])

    def test_cli_guard_writes_repaired_cfg(self):
        profile_path = self.tmp / "profile.json"
        profile_path.write_text(json.dumps(anima_profile()), encoding="utf-8")
        cfg_path = self.tmp / "cfg.json"
        cfg_path.write_text(json.dumps({"nag": {"enabled": True}, "ref_adapter": {"enabled": True}}), encoding="utf-8")
        out = self.tmp / "fixed.json"
        code, report = self.run_cli_json("scene", "guard", "--graph", str(cfg_path), "--template-profile", str(profile_path),
                                         "--models-root", str(self.tmp), "--out", str(out))
        self.assertEqual(code, 0, report)
        self.assertEqual(report["guards"]["1"], "fixed")
        self.assertFalse(json.loads(out.read_text(encoding="utf-8"))["nag"]["enabled"])
        code, report = self.run_cli_json("scene", "guard", "--graph", str(cfg_path), "--template-profile", str(profile_path),
                                         "--strict")
        self.assertEqual(code, 1)
        self.assertIn("guard 1", report["error"])


class StudioGraphBuildTests(MisenTestCase):
    def test_gate_a_cover_graph_is_text_free(self):
        asset = {"asset_id": "cover_1", "kind": "cover", "template": "T1", "character": "adult woman",
                 "bg": "rooftop at dusk", "safety": "safe_clothed", "poster_title": "Invented Title Words"}
        graph = studio_graph.build_comfy_graph(asset)
        self.assertEqual({node["class_type"] for node in graph.values()},
                         {"CrackPromptComposer", "CrackStyleEngine", "SaveImage"})
        self.assertNotIn("Invented Title Words", json.dumps(graph))
        self.assertEqual(graph["style"]["inputs"]["aspect_ratio"], "2:3")
        self.assertEqual(graph["style"]["inputs"]["speed_tier"], "Master_2K_Pure")
        with self.assertRaises(ValueError):
            studio_graph.build_comfy_graph({**asset, "aspect": "3:2"})
        with self.assertRaises(ValueError):
            studio_graph.build_comfy_graph({**asset, "final_tier": "Master_2K_Fast"})
        queue = studio_graph.sort_batch_queue([
            {"asset_id": "cut", "kind": "card", "phase": "gate_a"}, {"asset_id": "late", "kind": "cover", "phase": "gate_b"},
            {"asset_id": "cover", "kind": "cover", "phase": "gate_a"}])
        self.assertEqual([a["asset_id"] for a in queue], ["cover", "cut", "late"])

    def test_plan_normalisation_rejects_bad_assets(self):
        plan = {"spec_hash": "a" * 64, "template": "T1", "assets": [{"asset_id": "a", "kind": "card"}]}
        normal = studio_graph.normalize_plan(plan)
        self.assertEqual(normal["assets"][0]["template"], "T1")
        for bad in ({**plan, "spec_hash": "short"}, {**plan, "assets": [{"asset_id": "a"}, {"asset_id": "A"}]},
                    {**plan, "assets": [{"asset_id": "a", "phase": "gate_c"}]},
                    {**plan, "assets": [{"asset_id": "a", "seed": -1}]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                studio_graph.normalize_plan(bad)


PIPELINE_REGISTRY = {
    "default_clip": "clip.safetensors", "default_clip_type": "qwen_image", "default_vae": "vae.safetensors",
    "default_snapref_adapter": "adapter.safetensors",
    "templates": {"X9_Sample (note)": {"backend": "anima", "pure_unet_merged": "pure.safetensors",
                                       "flash_unet_merged": "flash.safetensors", "refs": ["refs/a.png", "refs/b.png"],
                                       "trig": "@style", "neg_style": "flat shading"}},
    "speed_tiers": {"Pure_10s (draft)": {}, "Master_2K_Pure (final)": {}}, "aspect_ratios": {},
}
_FAST = {"cfg": 1.0, "sampler_name": "er_sde", "scheduler": "beta"}
_MULTI = {"unet": "flash", "detailer": 0.65, "ref_megapixels": 0.35, "steps": 6, **_FAST}
PIPELINE_PROFILE = {"profile_id": "x9_family", "template_ids": ["X9", "X8"], "pipelines": {"twopass": {
    "template_ids": ["X9"], "detailer_lora": "detail.safetensors", "upscale_model": "up2x.safetensors",
    "quality_tags": "best quality", "safety_tag": "safe", "wear_guard": "opaque lined garment",
    "negative_solo": "bad hands, {neg_style}, watermark", "negative_multi": "clone face, {neg_style}",
    "sizes": {"3:2": [[1216, 832], [1824, 1216], [2208, 1472]], "2:3": [[832, 1216], [1216, 1824], [1472, 2208]]},
    "modes": {
        "solo": {"stage1": {"unet": "pure", "detailer": 0.35, "ref_megapixels": 0.5, "steps": 15, "cfg": 3.8,
                            "sampler_name": "euler", "scheduler": "simple"},
                 "stage2": {"detailer": 0.45, "steps": 4, "denoise": 0.36, **_FAST}},
        "duo": {"stage1": _MULTI, "stage2": {"detailer": 0.65, "steps": 4, "denoise": 0.35, **_FAST},
                "bands": [[0.0, 0.52], [0.48, 1.0]], "region_strength": 1.25},
        "empty": {"stage1": _MULTI, "stage2": {"detailer": 0.65, "steps": 5, "denoise": 0.4, **_FAST}},
    }}}}


class PipelineGraphTests(MisenTestCase):
    """Cuts with a ``pipeline`` field are drawn by the profile's two-pass recipe, not by the engine node."""

    SOLO = {"asset_id": "solo_1", "kind": "cut", "template": "X9", "pipeline": "twopass", "seed": 7,
            "character": "1girl, solo, adult woman, 28 years old, (short black hair:2.0)", "costume": "cream sweater",
            "pose": "seated at a desk", "expression": "calm gaze", "bg": "small studio at night",
            "negative_text": "long hair"}
    DUO = {**SOLO, "asset_id": "duo_1", "composition": "two_shot", "character": "1girl, 1boy, two adults facing each other",
           "regions": ["1girl on left, adult woman, 30 years old", "1boy on right, adult man, 58 years old"]}
    EMPTY = {"asset_id": "room_1", "kind": "cut", "template": "X9", "pipeline": "twopass", "tier": 4,
             "composition": "empty_location", "bg": "no humans, empty control room at night"}

    def setUp(self):
        super().setUp()
        patcher = unittest.mock.patch.object(studio_graph, "resolve_profile", return_value=PIPELINE_PROFILE)
        patcher.start()
        self.addCleanup(patcher.stop)

    def build(self, asset, **kwargs):
        return studio_graph.build_comfy_graph(asset, registry=PIPELINE_REGISTRY, **kwargs)

    @staticmethod
    def of_class(graph, name):
        return [node["inputs"] for node in graph.values() if node["class_type"] == name]

    def test_solo_composes_on_the_pure_unet_then_refines_on_the_fast_one(self):
        graph = self.build(self.SOLO)
        self.assertNotIn("CrackStyleEngine", {node["class_type"] for node in graph.values()})
        self.assertEqual(sorted(i["unet_name"] for i in self.of_class(graph, "UNETLoader")),
                         ["flash.safetensors", "pure.safetensors"])
        self.assertEqual(sorted(i["strength_model"] for i in self.of_class(graph, "LoraLoaderModelOnly")), [0.35, 0.45])
        compose, refine = graph["compose"]["inputs"], graph["refine"]["inputs"]
        self.assertEqual((compose["steps"], compose["cfg"], compose["sampler_name"], compose["denoise"]),
                         (15, 3.8, "euler", 1.0))
        self.assertEqual((refine["steps"], refine["cfg"], refine["sampler_name"], refine["scheduler"], refine["denoise"]),
                         (4, 1.0, "er_sde", "beta", 0.36))
        self.assertEqual(compose["model"], ["snap", 0])
        self.assertNotEqual(refine["model"], ["snap", 0])
        self.assertEqual(compose["seed"], 7)
        self.assertEqual(graph["snap"]["inputs"]["ref_megapixels"], 0.5)
        self.assertEqual(graph["positive"]["inputs"]["text"],
                         "@style, best quality, safe, opaque lined garment, 1girl, solo, adult woman, 28 years old, "
                         "(short black hair:2.0), cream sweater, seated at a desk, calm gaze, small studio at night")
        self.assertEqual(graph["negative"]["inputs"]["text"], "bad hands, flat shading, watermark, long hair")
        self.assertEqual(graph["latent"]["inputs"]["width"], 1216)
        self.assertEqual((graph["latent_up"]["inputs"]["width"], graph["latent_up"]["inputs"]["height"]), (1824, 1216))
        self.assertEqual((graph["final_size"]["inputs"]["width"], graph["final_size"]["inputs"]["height"]), (2208, 1472))
        self.assertEqual(graph["save"]["inputs"]["images"], ["final_size", 0])

    def test_male_solo_keeps_the_safety_tag_without_the_garment_guard(self):
        text = self.build({**self.SOLO, "gender": "male", "character": "1boy, solo, adult man, 58 years old"})
        self.assertTrue(text["positive"]["inputs"]["text"].startswith("@style, best quality, safe, 1boy, solo"))

    def test_cover_uses_the_portrait_sizes(self):
        graph = self.build({**self.SOLO, "asset_id": "cover", "kind": "cover"})
        self.assertEqual((graph["latent"]["inputs"]["width"], graph["latent"]["inputs"]["height"]), (832, 1216))
        self.assertEqual((graph["final_size"]["inputs"]["width"], graph["final_size"]["inputs"]["height"]), (1472, 2208))

    def test_duo_masks_one_region_prompt_per_person(self):
        graph = self.build(self.DUO, band_masks=["crack_batch/left.png", "crack_batch/right.png"])
        self.assertEqual([i["unet_name"] for i in self.of_class(graph, "UNETLoader")], ["flash.safetensors"])
        self.assertEqual([i["strength_model"] for i in self.of_class(graph, "LoraLoaderModelOnly")], [0.65])
        areas = self.of_class(graph, "ConditioningSetMask")
        self.assertEqual([a["strength"] for a in areas], [1.25, 1.25])
        self.assertEqual(graph["band0"]["inputs"]["image"], "crack_batch/left.png")
        self.assertEqual(graph["region1"]["inputs"]["text"], "@style, best quality, 1boy on right, adult man, 58 years old")
        self.assertTrue(graph["positive"]["inputs"]["text"].startswith("@style, best quality, safe, 1girl, 1boy"))
        self.assertEqual(graph["compose"]["inputs"]["positive"], ["region_join1", 0])
        self.assertEqual(graph["refine"]["inputs"]["positive"], ["region_join1", 0])
        self.assertEqual((graph["compose"]["inputs"]["steps"], graph["compose"]["inputs"]["cfg"]), (6, 1.0))
        self.assertEqual((graph["refine"]["inputs"]["steps"], graph["refine"]["inputs"]["denoise"]), (4, 0.35))
        self.assertEqual(graph["negative"]["inputs"]["text"], "clone face, flat shading, long hair")
        for bad in ({**self.DUO, "regions": ["only one"]}, {k: v for k, v in self.DUO.items() if k != "regions"}):
            with self.subTest(bad=bad.get("regions")), self.assertRaises(ValueError):
                self.build(bad, band_masks=["a.png", "b.png"])
        with self.assertRaises(ValueError):
            self.build(self.DUO)

    def test_empty_cut_has_no_person_guard(self):
        graph = self.build(self.EMPTY)
        self.assertEqual(graph["positive"]["inputs"]["text"], "@style, best quality, no humans, empty control room at night")
        self.assertEqual((graph["refine"]["inputs"]["steps"], graph["refine"]["inputs"]["denoise"]), (5, 0.4))
        self.assertEqual(studio_graph.pipeline_band_masks(self.EMPTY), [])

    def test_refusals(self):
        cases = {
            "unknown pipeline": {**self.SOLO, "pipeline": "missing"},
            "template outside the recipe": {**self.SOLO, "template": "X8"},
            "age-gated safety": {**self.SOLO, "safety": "adult_private"},
            "two-shot cover": {**self.DUO, "kind": "cover"},
            "character anchors": {**self.SOLO, "anchors": ["anchors/a.png"]},
            "unsupported aspect": {**self.SOLO, "aspect": "16:9"},
            "landscape cover": {**self.SOLO, "kind": "cover", "aspect": "3:2"},
        }
        for name, asset in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.build(asset, band_masks=["a.png", "b.png"])
        with self.assertRaises(ValueError):
            studio_graph.build_comfy_graph(self.SOLO)

    def test_engine_path_is_unchanged_without_the_field(self):
        asset = {key: value for key, value in self.SOLO.items() if key != "pipeline"}
        graph = studio_graph.build_comfy_graph(asset)
        self.assertIn("CrackStyleEngine", {node["class_type"] for node in graph.values()})
        self.assertEqual(studio_graph.pipeline_band_masks(asset), [])

    def test_template_summary_lists_the_recipes_of_that_template(self):
        registry = rig.TemplateRegistry(profiles={"x9_family": PIPELINE_PROFILE}, layer_of={"x9_family": "ring1"},
                                        by_template_id={"X9": "x9_family", "X8": "x9_family"})
        self.assertEqual(prompt_canon.profile_summary("X9", registry)["pipelines"], ["twopass"])
        self.assertEqual(prompt_canon.profile_summary("X8", registry)["pipelines"], [])


@requires_visual
class PipelineBatchTests(MisenTestCase):
    """The batch runner uploads region masks and checks node classes instead of the engine sockets."""

    class Server:
        def __init__(self, missing=()):
            self.missing, self.asked, self.uploads, self.graphs = set(missing), [], [], []

        async def request(self, method, path, **kwargs):
            name = path.rsplit("/", 1)[-1]
            self.asked.append(name)
            return {} if name == "CrackStyleEngine" or name in self.missing else {name: {"input": {}}}

        async def upload(self, payload):
            self.uploads.append(payload)
            return studio_graph._hashed_names([payload])[0]

        async def render(self, graph):
            from PIL import Image

            self.graphs.append(graph)
            out = io.BytesIO()
            Image.new("RGB", (96, 64), (90, 90, 90)).save(out, "PNG")
            return out.getvalue()

    def setUp(self):
        super().setUp()
        patcher = unittest.mock.patch.object(studio_graph, "resolve_profile", return_value=PIPELINE_PROFILE)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.plan = studio_graph.normalize_plan({"spec_hash": "a" * 64, "assets": [
            PipelineGraphTests.DUO, PipelineGraphTests.SOLO]})

    def run_batch(self, server):
        import asyncio

        return asyncio.run(studio_graph.run_batch(
            server, self.plan, studio_graph.sort_batch_queue(self.plan["assets"], "gate_a"), PIPELINE_REGISTRY,
            root=self.tmp, base=self.tmp, phase="gate_a", resume=False, qa_path=self.tmp / "qa.json"))

    def test_band_mask_covers_its_side_only(self):
        from PIL import Image

        left, right = studio_graph.pipeline_band_masks(PipelineGraphTests.DUO)
        with Image.open(io.BytesIO(left)) as picture:
            self.assertEqual(picture.size, (1824, 1216))
            self.assertGreater(picture.getpixel((200, 600))[0], 250)
            self.assertLess(picture.getpixel((1600, 600))[0], 5)
        with Image.open(io.BytesIO(right)) as picture:
            self.assertLess(picture.getpixel((200, 600))[0], 5)
            self.assertGreater(picture.getpixel((1600, 600))[0], 250)

    def test_batch_renders_without_the_engine_node(self):
        server = self.Server()
        result = self.run_batch(server)
        self.assertEqual([row["state"] for row in result["assets"]], ["draft_selected", "draft_selected"])
        self.assertEqual(len(server.uploads), 2)
        duo = next(graph for graph in server.graphs if "band0" in graph)
        self.assertEqual([duo["band0"]["inputs"]["image"], duo["band1"]["inputs"]["image"]],
                         studio_graph._hashed_names(server.uploads))
        self.assertIn("SnapRef", server.asked)
        self.assertEqual(server.asked.count("KSampler"), 1)
        self.assertTrue((self.tmp / "assets" / "media_upload" / "chunk_01" / "solo_1.webp").is_file())

    def test_plan_dry_run_names_the_masks_by_hash(self):
        graphs = studio_graph.dry_run_graphs(self.plan, self.tmp, "gate_a", PIPELINE_REGISTRY)["graphs"]
        self.assertRegex(graphs["duo_1"]["band0"]["inputs"]["image"], r"^crack_batch/[0-9a-f]{64}\.png$")
        self.assertIn("compose", graphs["solo_1"])

    def test_missing_node_class_is_reported_as_unavailable(self):
        with self.assertRaises(studio_graph.ComfyUnavailable):
            self.run_batch(self.Server(missing={"SnapRef"}))

    def test_engine_cut_still_needs_the_engine_node(self):
        engine = {key: value for key, value in PipelineGraphTests.SOLO.items() if key != "pipeline"}
        self.plan = studio_graph.normalize_plan({"spec_hash": "a" * 64, "assets": [engine]})
        with self.assertRaises(studio_graph.ComfyUnavailable):
            self.run_batch(self.Server())


@requires_visual
class StudioPixelTests(MisenTestCase):
    def _png(self, name: str, array) -> Path:
        from PIL import Image

        path = self.tmp / name
        Image.fromarray(array).save(path)
        return path

    def test_title_is_typeset_only_on_the_delivery_master(self):
        from PIL import Image
        import numpy as np

        master = self.tmp / "master.png"
        Image.new("RGB", (400, 600), (70, 90, 140)).save(master)
        before = rig.sha256_file(master)
        receipt = studio_graph.compose_poster_cover(master, "Invented Title", self.tmp / "poster.png")
        self.assertTrue(receipt["ok"])
        self.assertEqual(rig.sha256_file(master), before, "the text-free master is never modified")
        poster = np.asarray(Image.open(self.tmp / "poster.png").convert("RGB")).astype(int)
        source = np.asarray(Image.open(master).convert("RGB")).astype(int)
        self.assertEqual(poster.shape, source.shape)
        changed_rows = np.where(np.abs(poster - source).max(axis=(1, 2)) > 0)[0]
        self.assertGreater(changed_rows.size, 0)
        self.assertGreaterEqual(changed_rows.min(), source.shape[0] // 2 - 1, "the title band stays in the lower half")
        with self.assertRaises(ValueError):
            studio_graph.compose_poster_cover(master, "  ", self.tmp / "none.png")
        with self.assertRaises(ValueError):
            studio_graph.compose_poster_cover(master, "Title", self.tmp / "none.png", size=(400, 500))

    def _rng_image(self, seed: int, shape=(64, 96, 3)):
        import numpy as np

        return np.random.default_rng(seed).integers(0, 256, shape, dtype=np.uint8)

    def test_signed_plate_composite_keeps_every_unmasked_pixel(self):
        import numpy as np
        from PIL import Image

        h, w = 64, 96
        plate = self._rng_image(1, (h, w, 3))
        character = self._rng_image(2, (h, w, 3))
        mask = np.zeros((h, w), dtype=np.uint8)
        mask[20:50, 30:60] = 255
        ao = np.full((h, w), 255, dtype=np.uint8)
        ao[18:52, 28:62] = 120
        plate_path, char_path = self._png("pass1.png", plate), self._png("char.png", character)
        mask_path, ao_path = self._png("mask.png", mask), self._png("ao.png", ao)
        receipt = studio_graph.composite_character_onto_signed_plate(
            plate_path, char_path, mask_path, pass5_contact_ao_path=ao_path, seam_feather_px=2, out_path=self.tmp / "out.png")
        self.assertEqual(receipt["unmasked_max_pixel_diff"], 0)
        self.assertGreater(receipt["character_pixels"], 0)
        self.assertGreater(receipt["contact_band_pixels"], 0)
        self.assertEqual(receipt["plate_sha256"], rig.sha256_file(plate_path))
        out = np.asarray(Image.open(self.tmp / "out.png").convert("RGB"))
        outside = np.ones((h, w), dtype=bool)
        outside[16:54, 26:64] = False
        self.assertTrue((out[outside] == plate[outside]).all())
        self.assertTrue((out[24:46, 34:56] != plate[24:46, 34:56]).any())
        self.assertEqual(receipt["out_sha256"], rig.sha256_file(self.tmp / "out.png"))

    def test_foreground_occluders_stay_on_top_of_the_character(self):
        import numpy as np

        h, w = 48, 64
        plate = self._rng_image(3, (h, w, 3))
        character = np.full((h, w, 3), 255, dtype=np.uint8)
        mask = np.full((h, w), 255, dtype=np.uint8)
        ids = np.zeros((h, w, 3), dtype=np.uint8)
        ids[:, 32:] = (10, 200, 30)
        receipt = studio_graph.composite_character_onto_signed_plate(
            self._png("p.png", plate), self._png("c.png", character), self._png("m.png", mask),
            pass4_object_id_path=self._png("ids.png", ids), foreground_object_colors=[(10, 200, 30)], seam_feather_px=0,
            out_path=self.tmp / "o.png")
        from PIL import Image

        out = np.asarray(Image.open(self.tmp / "o.png").convert("RGB"))
        self.assertTrue((out[:, 32:] == plate[:, 32:]).all())
        self.assertTrue((out[:, :32] == 255).all())
        self.assertEqual(receipt["occluded_pixels"], h * 32)
        self.assertEqual(receipt["unmasked_max_pixel_diff"], 0)

    def test_plate_signature_is_verified_before_compositing(self):
        import numpy as np
        from misen import stage_3d

        h, w = 24, 32
        camera = self.tmp / "cam"
        camera.mkdir()
        for name in stage_3d.PASS_FILES:
            self._png(f"cam/{name}", self._rng_image(hash(name) % 1000, (h, w, 3)))
        (camera / "object_id_legend.json").write_text("{}", encoding="utf-8")
        (self.tmp / "layout.json").write_text("{}", encoding="utf-8")
        manifest = stage_3d.write_stage_plate_manifest(
            camera, location_id="loc_x", layout_rev=1, camera_id="cam", resolution=(w, h),
            layout_path=self.tmp / "layout.json", blend_path=None, blender_pid=1, blender_exit_code=0,
            blender_exit_verified=True)
        character = self._png("char.png", self._rng_image(5, (h, w, 3)))
        mask = self._png("mask.png", np.pad(np.full((8, 8), 255, dtype=np.uint8), ((8, 8), (12, 12))))
        plate = camera / stage_3d.PASS_FILES[0]
        receipt = studio_graph.composite_character_onto_signed_plate(plate, character, mask, stage_manifest_path=manifest)
        self.assertEqual(receipt["unmasked_max_pixel_diff"], 0)
        self._png("cam/" + stage_3d.PASS_FILES[0], self._rng_image(77, (h, w, 3)))
        with self.assertRaises(studio_graph.PlateSignatureError):
            studio_graph.composite_character_onto_signed_plate(plate, character, mask, stage_manifest_path=manifest)
        code, report = self.run_cli_json("scene", "composite", "--plate", str(plate), "--character", str(character),
                                         "--mask", str(mask), "--stage-manifest", str(manifest), "--out", str(self.tmp / "x.png"))
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])

    def test_inpaint_stitch_allows_one_pass_aligned_crop_and_untouched_outside(self):
        import numpy as np

        h, w = 64, 96
        original = self._rng_image(10, (h, w, 3))
        mask = np.zeros((h, w), dtype=np.uint8)
        mask[16:48, 32:64] = 255
        result = original.copy()
        result[16:48, 32:64] = 255 - result[16:48, 32:64]
        paths = [self._png(n, a) for n, a in (("o.png", original), ("r.png", result), ("m.png", mask))]
        good = studio_graph.verify_inpaint_stitch(*paths, crop_box=(32, 16, 64, 48))
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["unmasked_max_pixel_diff"], 0)
        self.assertEqual(good["masked_pixels"], 32 * 32)

        leaked = result.copy()
        leaked[0, 0] = (leaked[0, 0].astype(int) + 1) % 256
        bad = studio_graph.verify_inpaint_stitch(paths[0], self._png("leak.png", leaked), paths[2])
        self.assertFalse(bad["ok"])
        self.assertGreater(bad["unmasked_max_pixel_diff"], 0)
        self.assertEqual(bad["changed_pixels_outside_mask"], 1)
        two = studio_graph.verify_inpaint_stitch(*paths, passes_used=2)
        self.assertFalse(two["ok"])
        self.assertIn("2 inpaint passes", two["errors"][0])
        misaligned = studio_graph.verify_inpaint_stitch(*paths, crop_box=(30, 16, 63, 48))
        self.assertIn("multiple of 16", " ".join(misaligned["errors"]))
        empty = studio_graph.verify_inpaint_stitch(paths[0], paths[0], self._png("zero.png", np.zeros((h, w), dtype=np.uint8)))
        self.assertIn("mask is empty", empty["errors"])
        with self.assertRaises(ValueError):
            studio_graph.verify_inpaint_stitch(paths[0], paths[1], self._png("small.png", np.zeros((8, 8), dtype=np.uint8)))
        code, report = self.run_cli_json("scene", "inpaint-check", "--original", str(paths[0]), "--result", str(paths[1]),
                                         "--mask", str(paths[2]), "--crop", "32,16,64,48")
        self.assertEqual((code, report["ok"]), (0, True))
        code, report = self.run_cli_json("scene", "inpaint-check", "--original", str(paths[0]), "--result", str(paths[1]),
                                         "--mask", str(paths[2]), "--passes", "2")
        self.assertEqual(code, 1)

    def test_delivery_webp_is_lossless_vp8l_under_the_byte_cap(self):
        import numpy as np

        art = np.zeros((96, 128, 3), dtype=np.uint8)
        art[..., 0] = np.linspace(0, 255, 128, dtype=np.uint8)[None, :]
        art[..., 1] = np.linspace(255, 0, 96, dtype=np.uint8)[:, None]
        path = self._png("art.png", art)
        data, receipt = studio_graph.encode_webp(path)
        self.assertEqual(studio_graph.MAX_WEBP_BYTES, 4_850_000)
        self.assertLessEqual(len(data), 4_850_000)
        self.assertEqual((receipt["webp_codec"], receipt["chunk"], receipt["lossless"]), ("VP8L", "VP8L", True))
        self.assertEqual(studio_graph.webp_chunk_type(data), "VP8L")
        from PIL import Image
        import io

        decoded = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
        self.assertTrue((decoded == art).all(), "lossless delivery is bit exact")
        out = self.tmp / "delivery.webp"
        out.write_bytes(data)
        self.assertEqual(visual_qa.webp_delivery_errors(out, "card"), [])
        self.assertTrue(visual_qa.plane1(out, {"image_kind": "any"})["ok"])

        noisy = self._png("noisy.png", self._rng_image(4, (128, 128, 3)))
        lossless_size = studio_graph.encode_webp(noisy)[1]["bytes"]
        capped, fallback = studio_graph.encode_webp(noisy, max_bytes=lossless_size - 1)
        self.assertEqual(fallback["webp_codec"], "VP8_size_capped")
        self.assertFalse(fallback["lossless"])
        self.assertIn(fallback["quality"], studio_graph.WEBP_FALLBACK_QUALITIES)
        self.assertLessEqual(len(capped), lossless_size - 1)
        with self.assertRaises(studio_graph.RenderFailed):
            studio_graph.encode_webp(noisy, max_bytes=64)
        code, report = self.run_cli_json("scene", "encode-webp", "--input", str(path), "--out", str(self.tmp / "cli.webp"))
        self.assertEqual((code, report["chunk"]), (0, "VP8L"))
        code, report = self.run_cli_json("scene", "encode-webp", "--input", str(path), "--out", str(self.tmp / "gate.webp"),
                                         "--require-lossless")
        self.assertEqual((code, report["webp_codec"]), (0, "VP8L"))
        capped_out = self.tmp / "capped.webp"
        code, report = self.run_cli_json("scene", "encode-webp", "--input", str(noisy), "--out", str(capped_out),
                                         "--max-bytes", str(lossless_size - 1), "--require-lossless")
        self.assertEqual((code, report["ok"], report["webp_codec"]), (1, False, "VP8_size_capped"))
        self.assertFalse(capped_out.exists(), "the delivery gate writes nothing when the result is lossy")

class SceneEnvironmentTests(MisenTestCase):
    def _comfy(self, version: str) -> Path:
        root = self.tmp / f"comfy_{version}"
        root.mkdir()
        (root / "comfyui_version.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
        return root

    def test_drift_compares_release_and_base_checkpoint(self):
        from misen import scene_env

        same = scene_env.environment_drift({}, comfy_root=self._comfy("0.47.4"))
        self.assertEqual((same["status"], same["warnings"]), ("match", []))
        newer = scene_env.environment_drift({}, comfy_root=self._comfy("0.48.0"))
        self.assertEqual(newer["status"], "drift")
        self.assertIn("0.48.0", newer["warnings"][0])
        unknown = scene_env.environment_drift({}, comfy_root=None)
        self.assertEqual(unknown["status"], "unknown")
        models = self.tmp / "models"
        (models / "diffusion_models").mkdir(parents=True)
        (models / "diffusion_models" / "base.safetensors").write_bytes(b"x" * 10)
        root = self._comfy("0.47.1")
        profile = {"base_checkpoint": "base.safetensors", "measured_environment": {"base_checkpoint_bytes": 10}}
        self.assertEqual(scene_env.environment_drift(profile, comfy_root=root, models=[models])["status"], "match")
        profile["measured_environment"]["base_checkpoint_bytes"] = 11
        self.assertEqual(scene_env.environment_drift(profile, comfy_root=root, models=[models])["status"], "drift")
        import hashlib

        profile["measured_environment"] = {"base_checkpoint_sha256": hashlib.sha256(b"y" * 10).hexdigest()}
        self.assertEqual(scene_env.environment_drift(profile, comfy_root=root, models=[models])["status"], "match",
                         "hashing is opt-in because base checkpoints are large")
        hashed = scene_env.environment_drift(profile, comfy_root=root, models=[models], check_hash=True)
        self.assertEqual(hashed["status"], "drift")
        self.assertEqual(scene_env.environment_drift(profile, comfy_root=root, models=[])["status"], "unknown")

    def test_preflight_reports_each_missing_piece_with_a_fix(self):
        from misen import scene_env

        def server(stats_version, node=True):
            def fetch(url, timeout):
                if url.endswith("/system_stats"):
                    return {"system": {"comfyui_version": stats_version}}
                return {"CrackStyleEngine": {}} if node else {}
            return fetch

        def offline(url, timeout):
            raise OSError("connection refused")

        models = self.tmp / "models"
        models.mkdir()
        root = self._comfy("0.47.4")
        ready = scene_env.preflight(url="http://127.0.0.1:8188", visual_python=None, comfy_root=root,
                                    models=[models], fetch=server("0.47.4"))
        self.assertEqual(ready["checks"]["comfyui"]["version"], "0.47.4")
        self.assertTrue(ready["checks"]["studio_node"]["ok"])
        self.assertEqual(ready["environment"]["status"], "match")
        no_node = scene_env.preflight(url="http://x:1", visual_python=None, comfy_root=root, models=[models],
                                      fetch=server("0.47.4", node=False))
        self.assertFalse(no_node["ok"])
        self.assertIn("CrackStyleEngine", no_node["checks"]["studio_node"]["fix"])
        drifted = scene_env.preflight(url="http://x:1", visual_python=None, comfy_root=root, models=[models],
                                      fetch=server("0.49.0"))
        self.assertEqual(drifted["environment"]["status"], "drift")
        down = scene_env.preflight(url="http://x:1", visual_python=None, comfy_root=root,
                                   models=[self.tmp / "absent"], fetch=offline)
        self.assertFalse(down["ok"])
        self.assertIn("start ComfyUI", down["checks"]["comfyui"]["fix"])
        self.assertFalse(down["checks"]["studio_node"]["ok"])
        self.assertFalse(down["checks"]["models_root"]["ok"])

    def test_cli_template_show_guard_and_preflight_carry_environment(self):
        code, report = self.run_cli_json("scene", "template-show", "ANIMA_BASE")
        self.assertEqual(code, 0)
        self.assertIn(report["environment"]["status"], ("match", "drift", "unknown"))
        cfg = self.tmp / "cfg.json"
        cfg.write_text(json.dumps({"nag": {"enabled": False}}), encoding="utf-8")
        code, report = self.run_cli_json("scene", "guard", "--graph", str(cfg), "--template-profile", "anima_base_clean")
        self.assertEqual(code, 0, report)
        self.assertIn("status", report["environment"])
        code, report = self.run_cli_json("scene", "preflight", "--url", "http://127.0.0.1:9",
                                         "--models-root", str(self.tmp / "absent"))
        self.assertEqual((code, report["ok"]), (1, False))
        self.assertIn("fix", report["checks"]["comfyui"])


if __name__ == "__main__":
    unittest.main()
