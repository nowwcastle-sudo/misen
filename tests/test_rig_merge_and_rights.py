"""Ring 0 / Ring 1 merge rules, the two-axis licence gate and the code-level blocks that no setting can lift.

Every input is synthetic. The Ring 1 fixture is copied into an isolated MISEN_HOME by ``use_rig_fixture``.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import unittest
from pathlib import Path

from tests.base import MisenTestCase

from misen import colab_burst as colab
from misen import gate
from misen import prompt_canon as canon
from misen import rig as rigmod

SELF_TEST = (
    "import unittest\n"
    "from misen.rig import load_rig\n\n\n"
    "class FixtureSelfTest(unittest.TestCase):\n"
    "    def test_rig_is_active(self):\n"
    "        self.assertTrue(load_rig().active)\n"
)


def edit_json(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def anima_profile(**axes) -> dict:
    """The Ring 0 base profile with its licence axes replaced."""
    profile = copy.deepcopy(rigmod.load_templates(rigmod.load_rig()).find("ANIMA_BASE"))
    profile["rights_audit"].update(axes)
    return profile


class RingPrecedenceTest(MisenTestCase):
    def test_ring0_defaults_apply_without_a_rig(self):
        rig = rigmod.load_rig()
        self.assertFalse(rig.active)
        self.assertEqual(rig.get("judge.runner"), "claude")
        self.assertEqual(rig.get("judge.max_judge_calls_per_beat"), 6)
        self.assertEqual(rig.get("required_template_ids"), [])
        self.assertEqual([layer["layer"] for layer in rig.layers], ["ring0"])

    def test_ring1_overrides_ring0_and_objects_merge_key_by_key(self):
        self.use_rig_fixture()
        rig = rigmod.load_rig()
        self.assertTrue(rig.active)
        self.assertEqual(rig.get("judge.runner"), "cmd")
        self.assertEqual(rig.get("judge.max_judge_calls_per_beat"), 4)
        self.assertEqual(rig.get("judge.max_rerolls_per_beat"), None)
        self.assertEqual(rig.get("comfy.api_url"), "http://127.0.0.1:8188")
        self.assertEqual([layer["layer"] for layer in rig.layers], ["ring0", "ring1"])

    def test_arrays_and_scalars_replace_instead_of_merging(self):
        merged = rigmod.deep_merge({"a": [1, 2], "b": {"x": 1, "y": 2}, "c": "base"},
                                   {"a": [3], "b": {"y": 9}, "c": "ring1"})
        self.assertEqual(merged, {"a": [3], "b": {"x": 1, "y": 9}, "c": "ring1"})

    def test_environment_beats_ring1(self):
        home = self.use_rig_fixture()
        ring1_python = str(Path(sys.executable))
        edit_json(home / "rig.json", lambda d: d["python"].update(visual=ring1_python))
        self.assertEqual(rigmod.load_rig().tool("visual_python"), ring1_python)
        env_python = str(self.tmp / "env_python.exe")
        os.environ["MISEN_VISUAL_PYTHON"] = env_python
        self.assertEqual(rigmod.load_rig().tool("visual_python"), env_python)

    def test_tool_environment_names_are_kept(self):
        for name, variable in (("angelo", "ANGELO_EXE"), ("blender", "BLENDER_EXE"), ("nlm", "NLM_EXE")):
            os.environ[variable] = f"/opt/tools/{variable.lower()}"
            self.assertEqual(rigmod.load_rig().tool(name), f"/opt/tools/{variable.lower()}")

    def test_cli_flags_beat_environment_and_ring1(self):
        home = self.use_rig_fixture()
        from_rig = self.tmp / "rig_judge.py"
        from_cli = self.tmp / "cli_judge.py"
        for script in (from_rig, from_cli):
            script.write_text("print('{}')\n", encoding="utf-8")
        edit_json(home / "rig.json", lambda d: d["judge"].update(command=[sys.executable, str(from_rig)]))
        rig = rigmod.load_rig()
        self.assertIn(str(from_rig), gate.resolve_runner(rig).argv)
        chosen = gate.resolve_runner(rig, None, "cli-model", json.dumps([sys.executable, str(from_cli)]))
        self.assertEqual(chosen.name, "cmd")
        self.assertIn(str(from_cli), chosen.argv)
        self.assertNotIn(str(from_rig), chosen.argv)
        self.assertEqual(chosen.model, "cli-model")
        self.assertEqual(gate.resolve_runner(rig).model, "fixture-judge")

    def test_unknown_rig_keys_and_wrong_schema_are_rejected(self):
        home = self.use_rig_fixture()
        edit_json(home / "rig.json", lambda d: d.update(allow_blocked_models=True))
        with self.assertRaises(rigmod.RigError):
            rigmod.load_rig()
        edit_json(home / "rig.json", lambda d: (d.pop("allow_blocked_models"), d.update(schema="other/1")))
        with self.assertRaises(rigmod.RigError):
            rigmod.load_rig()


class TemplateRegistryTest(MisenTestCase):
    def test_ring1_templates_are_added_next_to_ring0(self):
        self.use_rig_fixture()
        registry = rigmod.load_templates()
        self.assertEqual(registry.layer_of["anima_base_clean"], "ring0")
        self.assertEqual(registry.layer_of["fixture_noir"], "ring1")
        self.assertEqual(registry.find("FX1")["profile_id"], "fixture_mix")
        self.assertEqual(registry.find("anima_base").get("profile_id"), "anima_base_clean")
        with self.assertRaises(rigmod.RigError):
            registry.find("NO_SUCH_TEMPLATE")

    def test_duplicate_profile_id_is_an_error(self):
        home = self.use_rig_fixture()
        clash = copy.deepcopy(rigmod.load_templates().find("ANIMA_BASE"))
        clash["template_ids"] = ["FXNEW"]
        (home / "profiles" / "templates" / "clash.json").write_text(json.dumps(clash), encoding="utf-8")
        with self.assertRaisesRegex(rigmod.RigError, "already defined"):
            rigmod.load_templates()

    def test_duplicate_template_id_is_an_error(self):
        home = self.use_rig_fixture()
        clash = copy.deepcopy(rigmod.load_templates().find("FXN"))
        clash["profile_id"] = "fixture_other"
        clash["template_ids"] = ["ANIMA_BASE"]
        (home / "profiles" / "templates" / "clash.json").write_text(json.dumps(clash), encoding="utf-8")
        with self.assertRaisesRegex(rigmod.RigError, "already covered"):
            rigmod.load_templates()

    def test_profile_without_id_is_an_error(self):
        home = self.use_rig_fixture()
        (home / "profiles" / "templates" / "anonymous.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(rigmod.RigError, "profile_id"):
            rigmod.load_templates()

    def test_doctor_reports_a_collision_instead_of_hiding_it(self):
        home = self.use_rig_fixture()
        clash = copy.deepcopy(rigmod.load_templates().find("FXN"))
        clash["profile_id"] = "anima_base_clean"
        (home / "profiles" / "templates" / "clash.json").write_text(json.dumps(clash), encoding="utf-8")
        report = rigmod.doctor()
        self.assertFalse(report["ok"])
        self.assertTrue(any("already defined" in e for e in report["errors"]))


class PolicyMergeTest(MisenTestCase):
    def test_ring0_policy_is_strict_and_carries_no_operator_terms(self):
        policy = rigmod.rights_policy()
        self.assertEqual(policy["sensitive_egress_keywords"], [])
        for track in rigmod.RELEASE_TRACKS:
            self.assertEqual(policy["track_policies"][track], {"unrecorded_license_policy": "block",
                                                                "explicit_nc_model_weights": "block",
                                                                "explicit_nc_other_assets": "block"})

    def test_ring1_override_replaces_only_listed_keys(self):
        self.use_rig_fixture()
        policy = rigmod.rights_policy()
        self.assertEqual(policy["track_policies"]["track_a_public_growth"]["explicit_nc_model_weights"], "allow")
        self.assertEqual(policy["track_policies"]["external_novel_webtoon"]["explicit_nc_model_weights"], "block")
        self.assertEqual(policy["decided"], "fixture operator policy")
        self.assertEqual(policy["schema"], "misen_rights_policy/1")
        self.assertTrue(policy["_layers"][1].startswith("ring1:"))

    def test_partial_track_override_keeps_the_other_rules(self):
        home = self.use_rig_fixture()
        override = home / "policies" / "rights_override.json"
        edit_json(override, lambda d: d.update(track_policies={"track_a_public_growth":
                                                                {"explicit_nc_model_weights": "warn"}}))
        rules = rigmod.rights_policy()["track_policies"]
        self.assertEqual(rules["track_a_public_growth"], {"unrecorded_license_policy": "block",
                                                          "explicit_nc_model_weights": "warn",
                                                          "explicit_nc_other_assets": "block"})
        self.assertEqual(rules["track_b_original_unreleased"]["unrecorded_license_policy"], "block")

    def test_array_keys_are_replaced_as_a_whole(self):
        home = self.use_rig_fixture()
        override = home / "policies" / "rights_override.json"
        edit_json(override, lambda d: d.update(sensitive_egress_keywords=["only-this"],
                                                track_families={"crack_storychat": ["track_a_public_growth"]}))
        policy = rigmod.rights_policy()
        self.assertEqual(policy["sensitive_egress_keywords"], ["only-this"])
        self.assertEqual(policy["track_families"], {"crack_storychat": ["track_a_public_growth"]})

    def test_keys_outside_the_allow_list_cannot_be_replaced(self):
        home = self.use_rig_fixture()
        override = home / "policies" / "rights_override.json"
        for key in ("blocked_generators", "allow_hunyuan3d", "unrecorded_license_policy"):
            edit_json(override, lambda d, key=key: d.update({key: "allow"}))
            with self.assertRaisesRegex(rigmod.RigError, "cannot be overridden"):
                rigmod.rights_policy()
            edit_json(override, lambda d, key=key: d.pop(key))

    def test_unknown_track_and_invalid_value_are_rejected(self):
        home = self.use_rig_fixture()
        override = home / "policies" / "rights_override.json"
        edit_json(override, lambda d: d["track_policies"].update(track_z={"unrecorded_license_policy": "allow"}))
        with self.assertRaisesRegex(rigmod.RigError, "unknown release track"):
            rigmod.rights_policy()
        edit_json(override, lambda d: (d["track_policies"].pop("track_z"),
                                        d["track_policies"]["track_a_public_growth"].update(
                                            explicit_nc_model_weights="shrug")))
        with self.assertRaisesRegex(rigmod.RigError, "not in"):
            rigmod.rights_policy()

    def test_sensitive_egress_keywords_come_only_from_ring1(self):
        self.assertEqual(colab.sensitive_keywords(), [])
        payload = {"note": "mentions fixture-secret-term here"}
        self.assertEqual(colab.scan_payload_for_pii(payload, keywords=colab.sensitive_keywords()), [])
        self.assertTrue(colab.build_colab_run_spec("comfy_batch_farm", "job.py", payload=payload)["ok"])
        self.use_rig_fixture()
        self.assertEqual(colab.sensitive_keywords(), ["fixture-secret-term"])
        findings = colab.scan_payload_for_pii(payload, keywords=colab.sensitive_keywords())
        self.assertEqual(findings, ["$.note: operator sensitive keyword"])
        self.assertNotIn("fixture-secret-term", " ".join(findings))
        with self.assertRaises(PermissionError):
            colab.build_colab_run_spec("comfy_batch_farm", "job.py", payload=payload)

    def test_ring0_sources_hold_no_operator_keyword_list(self):
        self.assertEqual(rigmod.DEFAULT_RIGHTS_POLICY["sensitive_egress_keywords"], [])
        self.assertEqual(list(rigmod.DEFAULT_CONFIG["required_template_ids"]), [])


class TightenOnlyTest(MisenTestCase):
    def test_function_accepts_tightening_and_rejects_loosening(self):
        base = {"max_rerolls": 5, "min_score": 60}
        merged, rejected = rigmod.tighten_only(base, {"max_rerolls": 3, "min_score": 70},
                                               lower_is_stricter=("max_rerolls",), higher_is_stricter=("min_score",))
        self.assertEqual((merged["max_rerolls"], merged["min_score"], rejected), (3, 70, []))
        merged, rejected = rigmod.tighten_only(base, {"max_rerolls": 9, "min_score": 10},
                                               lower_is_stricter=("max_rerolls",), higher_is_stricter=("min_score",))
        self.assertEqual((merged["max_rerolls"], merged["min_score"]), (5, 60))
        self.assertEqual(len(rejected), 2)

    def test_fields_that_are_not_tightenable_cannot_change(self):
        merged, rejected = rigmod.tighten_only({"strict": True}, {"strict": False}, lower_is_stricter=("max_rerolls",))
        self.assertEqual(merged["strict"], True)
        self.assertEqual(len(rejected), 1)

    def test_contract_cannot_loosen_rig_limits_when_sealed(self):
        project = self.tmp / "project"
        project.mkdir()
        contract = self.tmp / "contract.json"
        contract.write_text(json.dumps({"kind": "prose", "genre_profile": "thriller", "max_rerolls": 99}),
                            encoding="utf-8")
        with self.assertRaises(gate.GateError) as caught:
            gate.seal_contract(project, "beat-1", contract)
        self.assertIn("rejected", caught.exception.detail)
        contract.write_text(json.dumps({"kind": "prose", "genre_profile": "thriller", "max_rerolls": 2,
                                        "max_judge_calls": 3}), encoding="utf-8")
        sealed = gate.seal_contract(project, "beat-1", contract)
        self.assertEqual((sealed["max_rerolls"], sealed["max_judge_calls"]), (2, 3))


class TwoAxisLicenseTest(MisenTestCase):
    def audit(self, track: str, profile: dict):
        return canon.audit_release_track(track, profile=profile, template_id="ANIMA_BASE",
                                         policy=rigmod.rights_policy())

    def test_non_commercial_weights_with_commercial_outputs_pass_the_strict_default(self):
        profile = anima_profile()
        self.assertEqual(profile["rights_audit"]["output_commercial_allowed"], True)
        self.assertIn("Non-Commercial", profile["rights_audit"]["weights_license"])
        for track in rigmod.RELEASE_TRACKS:
            report = self.audit(track, profile)
            self.assertTrue(report["ok"], (track, report["errors"]))
            self.assertEqual(report["license_axes"]["output_commercial_allowed"], True)
            self.assertEqual(report["license_axes"]["redistribution_allowed"], False)

    def test_non_commercial_outputs_block_every_track_under_the_strict_default(self):
        profile = anima_profile(output_commercial_allowed=False)
        for track in rigmod.RELEASE_TRACKS:
            report = self.audit(track, profile)
            self.assertFalse(report["ok"], track)
            self.assertTrue(any("non-commercial" in e for e in report["errors"]), report["errors"])

    def test_unrecorded_output_axis_blocks_until_ring1_relaxes_it(self):
        profile = anima_profile(output_commercial_allowed=None)
        self.assertFalse(self.audit("track_a_public_growth", profile)["ok"])
        self.use_rig_fixture()
        relaxed = self.audit("track_a_public_growth", profile)
        self.assertTrue(relaxed["ok"], relaxed["errors"])

    def test_ring1_policy_relaxes_one_axis_per_track_only(self):
        profile = anima_profile(output_commercial_allowed=False)
        self.use_rig_fixture()
        self.assertTrue(self.audit("track_a_public_growth", profile)["ok"])
        self.assertTrue(self.audit("track_b_original_unreleased", profile)["ok"])
        external = self.audit("external_novel_webtoon", profile)
        self.assertFalse(external["ok"])
        self.assertTrue(any("does not extend" in e for e in external["errors"]), external["errors"])

    def test_report_names_the_policy_layers(self):
        self.use_rig_fixture()
        report = canon.audit_release_track("track_a_public_growth", asset_manifest=[])
        self.assertEqual(report["policy_layers"][0], "ring0")
        self.assertEqual(len(report["policy_layers"]), 2)
        policy = rigmod.rights_policy()
        self.assertEqual(policy["_layers"][0], "ring0")
        self.assertEqual(len(policy["_layers"]), 2)

    def test_unknown_release_track_is_an_error(self):
        report = canon.audit_release_track("track_zzz")
        self.assertFalse(report["ok"])


class HardcodedHunyuanBlockTest(MisenTestCase):
    PERMISSIVE = {track: {"unrecorded_license_policy": "allow_by_default", "explicit_nc_model_weights": "allow",
                          "explicit_nc_other_assets": "allow"} for track in rigmod.RELEASE_TRACKS}

    def permissive_rig(self) -> Path:
        home = self.use_rig_fixture()
        edit_json(home / "policies" / "rights_override.json",
                  lambda d: d.update(track_policies=copy.deepcopy(self.PERMISSIVE)))
        return home

    def hunyuan_spellings(self):
        return ("Hunyuan3D-2.1", "hunyuan3d_2_1_desk.glb", "HUNYUAN 3D 2mv", "hunyuan-3d")

    def test_asset_audit_blocks_it_on_every_track_even_with_everything_allowed(self):
        self.permissive_rig()
        for track in rigmod.RELEASE_TRACKS:
            for spelling in self.hunyuan_spellings():
                report = canon.audit_release_track(track, asset_manifest=[
                    {"name": "desk.glb", "generator": spelling, "license": "cc0", "commercial_ok": True}])
                self.assertFalse(report["ok"], (track, spelling))
                self.assertTrue(any(canon.KR_EXCLUSION_MESSAGE in e for e in report["errors"]))

    def test_colab_spec_blocks_it_under_a_permissive_rig(self):
        self.permissive_rig()
        for spelling in self.hunyuan_spellings():
            with self.assertRaises(PermissionError, msg=spelling):
                colab.build_colab_run_spec("comfy_batch_farm", f"{spelling}_job.py")
            with self.assertRaises(PermissionError, msg=spelling):
                colab.build_colab_run_spec("comfy_batch_farm", "job.py", payload={"mesh_model": spelling})

    def test_the_block_is_not_a_policy_key_or_a_rig_setting_or_an_environment_switch(self):
        home = self.permissive_rig()
        os.environ["MISEN_ALLOW_HUNYUAN3D"] = "1"
        os.environ["ALLOW_HUNYUAN3D"] = "1"
        override = home / "policies" / "rights_override.json"
        edit_json(override, lambda d: d.update(allow_hunyuan3d=True))
        with self.assertRaisesRegex(rigmod.RigError, "cannot be overridden"):
            rigmod.rights_policy()
        edit_json(override, lambda d: d.pop("allow_hunyuan3d"))
        edit_json(home / "rig.json", lambda d: d.update(allow_hunyuan3d=True))
        with self.assertRaisesRegex(rigmod.RigError, "unknown keys"):
            rigmod.load_rig()
        edit_json(home / "rig.json", lambda d: d.pop("allow_hunyuan3d"))
        with self.assertRaises(PermissionError):
            colab.build_colab_run_spec("trellis2_glb", "job.py", model="Hunyuan3D-2.1")
        self.assertTrue(canon.is_kr_excluded("Hunyuan3D-2.1"))
        with self.assertRaises(PermissionError):
            canon.assert_not_kr_excluded("hunyuan3d")

    def test_commercially_safe_assets_still_pass_so_the_block_is_not_blanket(self):
        report = canon.audit_release_track("track_a_public_growth", asset_manifest=[
            {"name": "desk.glb", "generator": "TRELLIS.2", "license": "MIT"}])
        self.assertTrue(report["ok"], report["errors"])


class NotionFailClosedTest(MisenTestCase):
    def test_no_rig_refuses(self):
        with self.assertRaises(rigmod.NotionProtectionMissing):
            rigmod.notion_protection()

    def test_missing_file_refuses(self):
        home = self.use_rig_fixture()
        (home / "integrations" / "notion.json").unlink()
        with self.assertRaisesRegex(rigmod.NotionProtectionMissing, "missing"):
            rigmod.notion_protection()

    def test_empty_or_blank_ids_refuse(self):
        home = self.use_rig_fixture()
        target = home / "integrations" / "notion.json"
        for ids in ([], ["   "], [None, 3]):
            edit_json(target, lambda d, ids=ids: d.update(protected_lorebook_page_ids=ids))
            with self.assertRaisesRegex(rigmod.NotionProtectionMissing, "empty"):
                rigmod.notion_protection()
        target.write_text("[]", encoding="utf-8")
        with self.assertRaises(rigmod.NotionProtectionMissing):
            rigmod.notion_protection()

    def test_configured_ids_are_returned_and_use_synthetic_values(self):
        self.use_rig_fixture()
        protection = rigmod.notion_protection()
        self.assertEqual(protection["protected_lorebook_page_ids"], ["00000000-0000-4000-8000-000000000001"])
        self.assertEqual(protection["protected_titles"], ["Lorebook"])

    def test_doctor_surfaces_the_state(self):
        home = self.use_rig_fixture()
        self.assertTrue(rigmod.doctor()["notion"]["ok"])
        (home / "integrations" / "notion.json").unlink()
        report = rigmod.doctor()
        self.assertFalse(report["notion"]["ok"])
        self.assertTrue(any("Notion cleanup disabled" in w for w in report["warnings"]))


class RigDoctorAndSelftestTest(MisenTestCase):
    def test_doctor_on_the_fixture_is_clean(self):
        self.use_rig_fixture()
        report = rigmod.doctor()
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["templates"]["missing_required"], [])
        self.assertIn("FX1", report["templates"]["template_ids"])
        self.assertTrue(report["leak_denylist"])
        self.assertEqual(report["rig"]["source"], "env")

    def test_doctor_fails_on_a_missing_required_template(self):
        home = self.use_rig_fixture()
        edit_json(home / "rig.json", lambda d: d.update(required_template_ids=["FX1", "NOPE"]))
        report = rigmod.doctor()
        self.assertFalse(report["ok"])
        self.assertEqual(report["templates"]["missing_required"], ["NOPE"])

    def test_doctor_fails_when_a_configured_tool_is_absent(self):
        home = self.use_rig_fixture()
        edit_json(home / "rig.json", lambda d: d["python"].update(visual=str(self.tmp / "absent" / "python.exe")))
        self.assertFalse(rigmod.doctor()["ok"])

    def test_doctor_cli_exit_codes(self):
        code, report = self.run_cli_json("rig", "doctor", "--json")
        self.assertEqual(code, 0, report)
        self.assertFalse(report["rig"]["active"])
        self.use_rig_fixture()
        code, report = self.run_cli_json("rig", "doctor", "--json")
        self.assertEqual((code, report["rig"]["active"]), (0, True))

    def test_templates_cli_names_the_owning_ring(self):
        self.use_rig_fixture()
        code, listing = self.run_cli_json("rig", "templates")
        self.assertEqual(code, 0)
        self.assertEqual(listing["fixture_mix"]["layer"], "ring1")
        self.assertEqual(listing["anima_base_clean"]["layer"], "ring0")

    def selftest_home(self, extra: dict[str, str] | None = None) -> Path:
        home = self.use_rig_fixture()
        tests = home / "tests"
        tests.mkdir(exist_ok=True)
        (tests / "test_fixture_selftest.py").write_text(SELF_TEST, encoding="utf-8")
        for name, body in (extra or {}).items():
            (tests / name).write_text(body, encoding="utf-8")
        return home

    def test_selftest_passes_a_green_ring1_suite(self):
        self.selftest_home()
        report = rigmod.selftest()
        self.assertTrue(report["ok"], report)
        self.assertEqual((report["ran"], report["failures"], report["errors"], report["skipped"]), (1, 0, 0, 0))

    def test_selftest_fails_on_a_failing_test(self):
        failing = "import unittest\n\n\nclass Red(unittest.TestCase):\n    def test_red(self):\n        self.fail('x')\n"
        self.selftest_home({"test_red.py": failing})
        report = rigmod.selftest()
        self.assertFalse(report["ok"])
        self.assertEqual(report["failures"], 1)

    def test_selftest_treats_a_skip_as_failure(self):
        skipping = ("import unittest\n\n\nclass Skipped(unittest.TestCase):\n    @unittest.skip('no')\n"
                    "    def test_skip(self):\n        pass\n")
        self.selftest_home({"test_skipped.py": skipping})
        report = rigmod.selftest()
        self.assertFalse(report["ok"])
        self.assertEqual(report["skipped"], 1)

    def test_selftest_without_a_rig_reports_input_problem(self):
        report = rigmod.selftest()
        self.assertFalse(report["ok"])
        self.assertEqual(report["ran"], 0)
        code, out, _ = self.run_cli("rig", "selftest", "--json")
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])


if __name__ == "__main__":
    unittest.main()
