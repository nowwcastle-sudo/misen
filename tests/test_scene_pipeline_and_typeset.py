"""Tests for extended scene pipelines, schema validation, scene_env guards, and declarative typesetting."""
from __future__ import annotations

import copy
import json
import time
import unittest
import unittest.mock
from pathlib import Path

from tests.base import MisenTestCase, requires_visual

from misen import rig, scene_env, studio_graph, typeset

AREA_REGISTRY = {
    "default_clip": "clip.safetensors",
    "default_clip_type": "qwen_image",
    "default_vae": "vae.safetensors",
    "default_snapref_adapter": "adapter.safetensors",
    "templates": {
        "Y1_Unmerged (sample)": {
            "backend": "anima",
            "base_checkpoint": "anima_base.safetensors",
            "trig": "@cool_chic",
            "neg_style": "glossy skin",
        }
    },
    "speed_tiers": {"Pure_10s (draft)": {}, "Master_2K_Pure (final)": {}},
    "aspect_ratios": {},
}

AREA_PROFILE = copy.deepcopy(rig.read_resource_json("profiles", "templates", "anima_base_clean.json"))
AREA_PROFILE.update(
    profile_id="y1_unmerged_family",
    template_ids=["Y1"],
    registry_template_keys=[],
    verified_capabilities=["anima_dual_prompt", "snap_ref_1p_pass1", "regional_2p_set_area"],
    pipelines={
        "area_2p": {
            "source": "unit_test",
            "template_ids": ["Y1"],
            "style_ref_mode": "none",
            "lora_stack": [
                {"name": "lora_a.safetensors", "weight": 0.65},
                {"name": "lora_b.safetensors", "weight": 0.35},
                {"name": "lora_c.safetensors", "weight": 0.25},
                {"name": "lora_d.safetensors", "weight": 0.2},
                {"name": "lora_e.safetensors", "weight": 0.15},
            ],
            "upscale_model": "up2x.safetensors",
            "quality_tags": "best quality",
            "safety_tag": "safe",
            "wear_guard": "opaque lined garment",
            "negative_solo": "bad hands, {neg_style}",
            "negative_multi": "clone face, {neg_style}",
            "sizes": {
                "3:2": [[1216, 832], [1824, 1216], [2208, 1472]],
                "2:3": [[832, 1216], [1216, 1824], [1472, 2208]],
            },
            "modes": {
                "solo": {
                    "stage1": {
                        "unet": "pure",
                        "steps": 20,
                        "cfg": 4.35,
                        "sampler_name": "er_sde",
                        "scheduler": "simple",
                    },
                    "stage2": {
                        "unet": "pure",
                        "seed_offset": 17,
                        "steps": 10,
                        "cfg": 4.1,
                        "denoise": 0.45,
                        "sampler_name": "euler",
                        "scheduler": "simple",
                    },
                },
                "duo": {
                    "region_mode": "set_area",
                    "region_strength": 0.82,
                    "stage1": {
                        "unet": "pure",
                        "steps": 18,
                        "cfg": 4.0,
                        "sampler_name": "er_sde",
                        "scheduler": "simple",
                    },
                    "stage2": {
                        "unet": "pure",
                        "seed_offset": 9,
                        "steps": 8,
                        "cfg": 3.9,
                        "denoise": 0.38,
                        "sampler_name": "euler",
                        "scheduler": "simple",
                    },
                },
            },
        },
        "cfg1_pipeline": {
            "template_ids": ["Y1"],
            "style_ref_mode": "none",
            "upscale_model": "up2x.safetensors",
            "quality_tags": "best quality",
            "negative_solo": "bad hands, {neg_style}",
            "negative_multi": "clone face, {neg_style}",
            "sizes": {"3:2": [[1216, 832], [1824, 1216], [2208, 1472]]},
            "modes": {
                "solo": {
                    "stage1": {
                        "unet": "pure",
                        "steps": 8,
                        "cfg": 1.0,
                        "sampler_name": "er_sde",
                        "scheduler": "beta",
                    },
                    "stage2": {
                        "unet": "pure",
                        "steps": 4,
                        "cfg": 1.0,
                        "denoise": 0.35,
                        "sampler_name": "er_sde",
                        "scheduler": "beta",
                    },
                }
            },
        },
        "high_denoise_low_cfg2": {
            "template_ids": ["Y1"],
            "style_ref_mode": "none",
            "upscale_model": "up2x.safetensors",
            "quality_tags": "best quality",
            "negative_solo": "bad hands, {neg_style}",
            "negative_multi": "clone face, {neg_style}",
            "sizes": {"3:2": [[1216, 832], [1824, 1216], [2208, 1472]]},
            "modes": {
                "solo": {
                    "stage1": {
                        "unet": "pure",
                        "steps": 16,
                        "cfg": 3.9,
                        "sampler_name": "euler",
                        "scheduler": "simple",
                    },
                    "stage2": {
                        "unet": "pure",
                        "steps": 6,
                        "cfg": 1.0,
                        "denoise": 0.50,
                        "sampler_name": "er_sde",
                        "scheduler": "beta",
                    },
                }
            },
        },
    },
)


class SchemaAndRigValidationTests(MisenTestCase):
    def test_area_profile_passes_template_schema(self):
        schema = rig.load_schema("template_profile")
        self.assertEqual(rig.validate_schema(AREA_PROFILE, schema), [])

    def test_schema_rejects_unknown_pipeline_field_and_capability(self):
        schema = rig.load_schema("template_profile")
        bad_cap = copy.deepcopy(AREA_PROFILE)
        bad_cap["verified_capabilities"].append("not_a_real_capability")
        self.assertTrue(rig.validate_schema(bad_cap, schema))

        bad_pipe = copy.deepcopy(AREA_PROFILE)
        bad_pipe["pipelines"]["area_2p"]["unexpected_knob"] = 123
        self.assertTrue(rig.validate_schema(bad_pipe, schema))

    def test_load_templates_raises_rig_error_on_invalid_ring1_profile(self):
        home = self.use_rig_fixture()
        broken = copy.deepcopy(AREA_PROFILE)
        broken["profile_id"] = "broken_schema_profile"
        broken["template_ids"] = ["BRK1"]
        broken["pipelines"]["area_2p"]["style_ref_mode"] = "invalid_mode"
        (home / "profiles" / "templates" / "broken.json").write_text(json.dumps(broken), encoding="utf-8")
        with self.assertRaisesRegex(rig.RigError, "invalid template profile"):
            rig.load_templates()


class PipelineSetAreaAndSafetyTests(MisenTestCase):
    SOLO = {
        "asset_id": "y1_solo",
        "kind": "cut",
        "template": "Y1",
        "pipeline": "area_2p",
        "seed": 100,
        "character": "1girl, solo, adult woman, 29 years old",
        "costume": "dark wool blazer",
        "bg": "minimal concrete lobby at dusk",
    }
    DUO = {
        **SOLO,
        "asset_id": "y1_duo",
        "composition": "two_shot",
        "character": "1girl, 1boy, two adults talking",
        "regions": [
            "1girl on left, adult woman, 29 years old",
            "1boy on right, adult man, 34 years old",
        ],
    }

    def setUp(self):
        super().setUp()
        patcher = unittest.mock.patch.object(studio_graph, "resolve_profile", return_value=AREA_PROFILE)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_style_ref_none_unmerged_lora_stack_and_seed_offset(self):
        graph = studio_graph.build_comfy_graph(self.SOLO, registry=AREA_REGISTRY)
        classes = {node["class_type"] for node in graph.values()}
        self.assertNotIn("SnapRef", classes)
        self.assertNotIn("LoadImage", classes)
        loras = [n["inputs"] for n in graph.values() if n["class_type"] == "LoraLoaderModelOnly"]
        self.assertEqual(len(loras), 5)
        self.assertEqual(loras[0]["lora_name"], "lora_a.safetensors")
        self.assertEqual(loras[-1]["lora_name"], "lora_e.safetensors")
        self.assertEqual(graph["pure_unet"]["inputs"]["unet_name"], "anima_base.safetensors")
        self.assertEqual(graph["compose"]["inputs"]["model"], ["pure_lora4", 0])
        self.assertEqual(graph["refine"]["inputs"]["model"], ["pure_lora4", 0])
        self.assertEqual(graph["compose"]["inputs"]["seed"], 100)
        self.assertEqual(graph["refine"]["inputs"]["seed"], 117)

    def test_set_area_duo_builds_scaled_two_pass_areas_without_masks(self):
        self.assertEqual(studio_graph.pipeline_band_masks(self.DUO), [])
        graph = studio_graph.build_comfy_graph(self.DUO, registry=AREA_REGISTRY)
        self.assertNotIn("ConditioningSetMask", {n["class_type"] for n in graph.values()})
        self.assertNotIn("SnapRef", {n["class_type"] for n in graph.values()})

        s1_left = graph["region_area_s1_0"]["inputs"]
        s1_right = graph["region_area_s1_1"]["inputs"]
        s2_left = graph["region_area_s2_0"]["inputs"]
        s2_right = graph["region_area_s2_1"]["inputs"]

        self.assertEqual((s1_left["x"], s1_left["y"], s1_left["width"], s1_left["height"], s1_left["strength"]),
                         (0, 0, 608, 832, 0.82))
        self.assertEqual((s1_right["x"], s1_right["y"], s1_right["width"], s1_right["height"], s1_right["strength"]),
                         (608, 0, 608, 832, 0.82))
        self.assertEqual((s2_left["x"], s2_left["y"], s2_left["width"], s2_left["height"], s2_left["strength"]),
                         (0, 0, 912, 1216, 0.82))
        self.assertEqual((s2_right["x"], s2_right["y"], s2_right["width"], s2_right["height"], s2_right["strength"]),
                         (912, 0, 912, 1216, 0.82))

        self.assertEqual(graph["compose"]["inputs"]["positive"], ["region_join_s1_1", 0])
        self.assertEqual(graph["refine"]["inputs"]["positive"], ["region_join_s2_1", 0])
        self.assertEqual(graph["refine"]["inputs"]["seed"], 109)

    def test_safe_alluring_gate_and_adult_private_refusal(self):
        allowed = studio_graph.build_comfy_graph({**self.SOLO, "safety": "safe_alluring"}, registry=AREA_REGISTRY)
        self.assertIn("compose", allowed)

        with self.assertRaisesRegex(ValueError, "safe_alluring"):
            studio_graph.build_comfy_graph(
                {**self.SOLO, "pipeline": "cfg1_pipeline", "safety": "safe_alluring"}, registry=AREA_REGISTRY
            )
        with self.assertRaisesRegex(ValueError, "safe_alluring"):
            studio_graph.build_comfy_graph(
                {**self.SOLO, "pipeline": "high_denoise_low_cfg2", "safety": "safe_alluring"}, registry=AREA_REGISTRY
            )
        with self.assertRaisesRegex(ValueError, "adult_private"):
            studio_graph.build_comfy_graph(
                {**self.SOLO, "pipeline": "cfg1_pipeline", "safety": "adult_private"}, registry=AREA_REGISTRY
            )

    def test_guard_4_blocks_pixel_decoder_with_set_area_duo(self):
        graph = studio_graph.build_comfy_graph(self.DUO, registry=AREA_REGISTRY)
        graph["pixel_dec"] = {
            "class_type": "AnimaPixelDecode",
            "inputs": {"samples": ["refine", 0], "vae": ["vae", 0]},
        }
        profile = copy.deepcopy(AREA_PROFILE)
        profile["verified_capabilities"].append("pixel_decoder_x2")
        with unittest.mock.patch.object(studio_graph, "resolve_profile", return_value=profile):
            result = studio_graph.validate_and_guard_anima_graph(
                graph, profile, allow_candidates=True, models_root=self.tmp / "models"
            )
        self.assertEqual(result["guards"]["4"], "fixed")
        self.assertEqual(result["cfg"]["conditioning_areas"], 4)
        self.assertEqual(result["cfg"]["decode"], studio_graph.PRODUCTION_DECODE)
        self.assertEqual(result["graph"]["pixel_dec"]["class_type"], "VAEDecode")


class SceneEnvSafetyTests(MisenTestCase):
    def test_preflight_flags_fp16_accumulation(self):
        models = self.tmp / "models"
        models.mkdir()
        root = self.tmp / "comfy"
        root.mkdir()
        (root / "comfyui_version.py").write_text('__version__ = "0.47.4"\n', encoding="utf-8")

        def bad_fetch(url, timeout):
            if url.endswith("/system_stats"):
                return {
                    "system": {
                        "comfyui_version": "0.47.4",
                        "argv": ["main.py", "--fast", "fp16_accumulation"],
                    }
                }
            return {"CrackStyleEngine": {}}

        bad = scene_env.preflight(url="http://127.0.0.1:8188", visual_python=None, comfy_root=root,
                                  models=[models], fetch=bad_fetch)
        self.assertFalse(bad["ok"])
        self.assertFalse(bad["checks"]["safe_flags"]["ok"])
        self.assertEqual(bad["checks"]["safe_flags"]["forbidden_found"], ["fp16_accumulation"])

        def clean_fetch(url, timeout):
            if url.endswith("/system_stats"):
                return {"system": {"comfyui_version": "0.47.4", "argv": ["main.py", "--listen"]}}
            return {"CrackStyleEngine": {}}

        clean = scene_env.preflight(url="http://127.0.0.1:8188", visual_python=None, comfy_root=root,
                                    models=[models], fetch=clean_fetch)
        self.assertTrue(clean["checks"]["safe_flags"]["ok"])
        self.assertEqual(clean["checks"]["safe_flags"]["forbidden_found"], [])

    def test_get_json_bypasses_proxy_for_loopback_hosts(self):
        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"ok": true}'

        class FakeOpener:
            def open(self, request, timeout=None):
                return FakeResp()

        for host_url in ("http://127.0.0.1:8188/system_stats",
                         "http://localhost:8188/system_stats",
                         "http://[::1]:8188/system_stats"):
            with self.subTest(url=host_url), unittest.mock.patch.object(
                scene_env.urllib.request, "build_opener", return_value=FakeOpener()
            ) as build_mock:
                data = scene_env._get_json(host_url, 2.0)
                self.assertEqual(data, {"ok": True})
                build_mock.assert_called_once()

    def test_get_json_blocks_file_and_non_http_schemes(self):
        for bad_url in (
            "file:///etc/passwd",
            "file://localhost/" + "C" + ":/Windows/win.ini",
            "ftp://127.0.0.1/file",
            "javascript:alert(1)",
            "http://127.0.0.1:8188/a b",
            "",
        ):
            with self.subTest(url=bad_url), unittest.mock.patch.object(
                scene_env.urllib.request, "urlopen", side_effect=AssertionError("must not open blocked URL")
            ):
                with self.assertRaises(ValueError):
                    scene_env._get_json(bad_url, 1.0)


class TypesetStdlibTests(MisenTestCase):
    def test_presets_and_badge_glyph_fallback(self):
        for name in ("default_cream", "playful_pop", "cool_editorial", "noir_gold"):
            resolved_name, preset = typeset.load_preset(name)
            self.assertEqual(resolved_name, name)
            self.assertIn("fill", preset)
        custom = self.tmp / "custom_preset.json"
        custom.write_text(json.dumps({"fill": "#123456"}), encoding="utf-8")
        cname, cpreset = typeset.load_preset(custom)
        self.assertEqual((cname, cpreset["fill"]), ("custom_preset", "#123456"))

        text, applied = typeset.sanitize_glyphs("ROMANCE · SEASON 1", None, glyph_check=lambda f, ch: False)
        self.assertEqual(text, "ROMANCE | SEASON 1")
        self.assertEqual(applied, [{"from": "\u00b7", "to": "|"}])

        kept, none_applied = typeset.sanitize_glyphs("ROMANCE · SEASON 1", None, glyph_check=lambda f, ch: True)
        self.assertEqual(kept, "ROMANCE · SEASON 1")
        self.assertEqual(none_applied, [])


@requires_visual
class TypesetPixelTests(MisenTestCase):
    def _master(self, name: str = "master.png", size=(400, 600), color=(40, 60, 90)) -> Path:
        from PIL import Image

        path = self.tmp / name
        Image.new("RGB", size, color).save(path)
        return path

    def test_refuses_overwriting_master(self):
        master = self._master()
        with self.assertRaisesRegex(ValueError, "덮어쓸 수 없습니다"):
            typeset.compose_poster_cover(master, "Title", master)

    def test_presets_badge_and_font_role_delegate_cleanly(self):
        master = self._master()
        out = self.tmp / "pop.png"
        with unittest.mock.patch.object(typeset, "_font_renders_glyph", return_value=False):
            receipt = typeset.compose_poster_cover(
                master, "Title", out, preset="playful_pop", badge="EP1 · NEW", font_role="title_heavy"
            )
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["preset"], "playful_pop")
        self.assertEqual(receipt["font_role"], "title_heavy")
        self.assertEqual(receipt["badge"], "EP1 | NEW")
        self.assertTrue(out.is_file())

    def test_gradient_compositing_accuracy_and_speed_on_2k_poster(self):
        import numpy as np
        from PIL import Image

        master = self._master("2k.png", size=(1000, 1500), color=(180, 180, 180))
        out = self.tmp / "2k_poster.png"
        t0 = time.perf_counter()
        receipt = typeset.compose_poster_cover(master, "Poster", out)
        elapsed = time.perf_counter() - t0
        self.assertTrue(receipt["ok"])
        self.assertLess(elapsed, 2.0)
        with Image.open(out) as im:
            arr = np.asarray(im.convert("RGB"))
        # Top half untouched, bottom edge darkened toward gradient_rgb
        self.assertTrue((arr[100, :, :] == 180).all())
        self.assertLess(int(arr[1495, 10, 0]), 40)

    def test_webp_lossless_enforcement_and_allow_lossy_opt_out(self):
        master = self._master()
        fake_lossy = (b"RIFF\x00\x00\x00\x00WEBP", {"webp_codec": "VP8_size_capped", "lossless": False, "bytes": 16})
        out = self.tmp / "poster.webp"
        with unittest.mock.patch.object(studio_graph, "encode_webp", return_value=fake_lossy):
            with self.assertRaisesRegex(ValueError, "VP8L"):
                typeset.compose_poster_cover(master, "Title", out)
            self.assertFalse(out.exists())

            receipt = typeset.compose_poster_cover(master, "Title", out, require_lossless=False)
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["webp"]["webp_codec"], "VP8_size_capped")
            self.assertTrue(out.is_file())

        cli_out = self.tmp / "cli_poster.webp"
        with unittest.mock.patch.object(studio_graph, "encode_webp", return_value=fake_lossy):
            code, report = self.run_cli_json(
                "scene", "typeset", "--image", str(master), "--title", "Title",
                "--out", str(cli_out), "--preset", "noir_gold", "--badge", "S1", "--font-role", "title_heavy"
            )
            self.assertEqual(code, 2)
            self.assertFalse(report["ok"])
            self.assertFalse(cli_out.exists())

            code, report = self.run_cli_json(
                "scene", "typeset", "--image", str(master), "--title", "Title",
                "--out", str(cli_out), "--preset", "noir_gold", "--allow-lossy"
            )
            self.assertEqual(code, 0, report)
            self.assertTrue(cli_out.is_file())


if __name__ == "__main__":
    unittest.main()
