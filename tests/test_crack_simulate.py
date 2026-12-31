"""Tests for the offline multi-turn story-chat simulator (`crack.simulate_session` & `misen crack simulate`)."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from tests.base import MisenTestCase

from misen import rig as rigmod
from misen.targets import crack

EXAMPLE_NAME = ("profiles", "examples", "two_scene_dual_example.json")


def load_spec() -> dict:
    example = copy.deepcopy(rigmod.read_resource_json(*EXAMPLE_NAME))
    return example["work_spec"]


def spec_with_stats_and_endings(*, unreachable: bool = False, invalid_ref: bool = False) -> dict:
    spec = load_spec()
    spec["stats"] = [
        {
            "id": "trust",
            "name": "신뢰도",
            "unit": "점",
            "min": 0,
            "max": 10,
            "default": 2,
            "levels": [
                {"min": 0, "max": 2, "prompt": "경계"},
                {"min": 3, "max": 5, "prompt": "탐색"},
                {"min": 6, "max": 8, "prompt": "협력"},
                {"min": 9, "max": 10, "prompt": "신임"},
            ],
            "delta_guide": {"조사": 2, "압박": 1},
        }
    ]
    conditions = [{"stat_id": "missing_stat" if invalid_ref else "trust", "op": ">=", "value": 99 if unreachable else 4}]
    spec["endings"] = [
        {
            "id": "end_truth",
            "name": "진실 도달",
            "rarity": "N",
            "min_turn": 10,
            "logic": "AND",
            "conditions": conditions,
            "trigger_prompt": "진실을 밝힌다",
            "epilogue": "등명기 불빛 아래 두 사람이 마주 섰다.",
        }
    ]
    spec["start_settings"][0]["stat_ids"] = ["trust"]
    spec["start_settings"][0]["ending_ids"] = ["end_truth"]
    return spec


def write_json(path: Path, value: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


class CrackSimulateTests(MisenTestCase):
    def test_clean_deterministic_8_and_50_turn_runs_pass(self) -> None:
        spec = load_spec()
        spec_path = write_json(self.tmp / "work_spec.json", spec)

        for turns in (8, 50):
            with self.subTest(turns=turns):
                code, report = self.run_cli_json(
                    "crack", "simulate", "--spec", str(spec_path), "--turns", str(turns)
                )
                self.assertEqual(code, 0, report)
                self.assertTrue(report["ok"])
                self.assertEqual(report["turns_executed"], turns)
                self.assertEqual(report["checks"]["ghostwriting"]["status"], "PASS")
                self.assertEqual(report["checks"]["turn_loops"]["status"], "PASS")
                self.assertEqual(report["checks"]["image_triggers"]["status"], "PASS")
                self.assertGreaterEqual(len(report["fired_cuts"]), 1)

    def test_ghostwriting_in_prologue_and_assistant_reply_hard_fails(self) -> None:
        spec_pro = load_spec()
        spec_pro["start_settings"][0]["prologue"] += "\n당신은 고개를 끄덕이며 일지를 덮었다."
        pro_path = write_json(self.tmp / "pro_ghost.json", spec_pro)
        code, rep = self.run_cli_json("crack", "simulate", "--spec", str(pro_path), "--turns", "5")
        self.assertEqual(code, 1)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["checks"]["ghostwriting"]["status"], "FAIL")

        spec = load_spec()
        spec["protagonist"] = {"name": "하람", "aliases": ["견습생"]}
        spec_path = write_json(self.tmp / "spec.json", spec)
        script = [
            {"user": "일지를 펼친다", "assistant": "무진은 밧줄을 내려놓았다. [무진_밧줄]"},
            {"user": "무진을 본다", "assistant": "**당신** | \"그건 내가 설명할게.\""},
            {"user": "기다린다", "assistant": "등명기 불빛이 창밖으로 길게 뻗어 나갔다."},
            {"user": "확인한다", "assistant": "세영이 계단 아래에서 올라오는 소리가 들렸다."},
            {"user": "대답한다", "assistant": "하람은 속으로 이미 결심했다고 느꼈다."},
        ]
        driver_path = write_json(self.tmp / "ghost_driver.json", script)
        code, rep = self.run_cli_json(
            "crack", "simulate", "--spec", str(spec_path), "--turns", "5", "--driver", str(driver_path)
        )
        self.assertEqual(code, 1)
        self.assertEqual(rep["checks"]["ghostwriting"]["status"], "FAIL")
        self.assertEqual(rep["checks"]["ghostwriting"]["value"], 2)

    def test_unmarked_npc_cast_does_not_false_positive_while_marked_pc_still_fails(self) -> None:
        spec = load_spec()
        spec["cast"] = [
            {"name": "강민수", "category": "강민수"},
            {"id": "P", "name": "서유진", "aliases": ["유진"]},
        ]
        npc_only_driver = [
            {"user": "강민수를 본다", "assistant": "강민수는 서류를 탁자 위에 내려놓았다. [무진_밧줄]"},
            {"user": "대답을 기다린다", "assistant": "강민수가 창문을 닫으며 등대 시계를 확인했다. [등대_자정]"},
        ]
        npc_rep = crack.simulate_session(spec, turns=2, driver=npc_only_driver)
        self.assertTrue(npc_rep["ok"], npc_rep["errors"])
        self.assertEqual(npc_rep["checks"]["ghostwriting"]["status"], "PASS")
        self.assertEqual(npc_rep["checks"]["ghostwriting"]["value"], 0)

        pc_ghost_driver = [
            {"user": "유진을 살핀다", "assistant": "서유진은 입술을 깨물며 이미 다 알고 있다고 생각했다. [무진_밧줄]"},
        ]
        pc_rep = crack.simulate_session(spec, turns=1, driver=pc_ghost_driver)
        self.assertFalse(pc_rep["ok"])
        self.assertEqual(pc_rep["checks"]["ghostwriting"]["status"], "FAIL")
        self.assertGreaterEqual(pc_rep["checks"]["ghostwriting"]["value"], 1)

    def test_turn_loop_detection_catches_identical_and_high_jaccard_repeats(self) -> None:
        spec = load_spec()
        spec_path = write_json(self.tmp / "spec.json", spec)

        identical = [
            {"user": "첫째 질문", "assistant": "무진이 젖은 밧줄을 탁자 위에 올려두고 창밖을 바라보았다. [무진_밧줄]"},
            {"user": "둘째 질문", "assistant": "무진이 젖은 밧줄을 탁자 위에 올려두고 창밖을 바라보았다. [무진_밧줄]"},
        ]
        ident_path = write_json(self.tmp / "ident.json", identical)
        code, rep = self.run_cli_json("crack", "simulate", "--spec", str(spec_path), "--turns", "2", "--driver", str(ident_path))
        self.assertEqual(code, 1)
        self.assertEqual(rep["checks"]["turn_loops"]["status"], "FAIL")

        near_dup = [
            {"user": "셋째 질문", "assistant": "무진이 젖은 밧줄을 탁자 위에 내려놓고 등명실 창밖의 어두운 안개 속 밤바다를 말없이 바라보았다. [무진_밧줄]"},
            {"user": "넷째 질문", "assistant": "무진이 젖은 밧줄을 탁자 위에 내려놓고 등명실 창밖의 어두운 안개 속 밤바다를 말없이 지켜보았다. [무진_밧줄]"},
        ]
        near_path = write_json(self.tmp / "near.json", near_dup)
        code, rep = self.run_cli_json("crack", "simulate", "--spec", str(spec_path), "--turns", "2", "--driver", str(near_path))
        self.assertEqual(code, 1)
        self.assertEqual(rep["checks"]["turn_loops"]["status"], "FAIL")

    def test_image_triggers_cap_overflow_unfired_warn_and_zero_cuts_info(self) -> None:
        spec = load_spec()
        spec_path = write_json(self.tmp / "spec.json", spec)

        # Unfired cuts: WARN (exit 0 normal, exit 1 --strict)
        unfired = [
            {"user": "안녕", "assistant": "등명실 창문 너머로 파도 소리가 들려온다."},
            {"user": "누구야", "assistant": "계단 아래쪽 문이 천천히 열리며 발소리가 멈춘다."},
        ]
        unfired_path = write_json(self.tmp / "unfired.json", unfired)
        code, rep = self.run_cli_json("crack", "simulate", "--spec", str(spec_path), "--turns", "2", "--driver", str(unfired_path))
        self.assertEqual(code, 0, rep)
        self.assertEqual(rep["checks"]["image_triggers"]["status"], "WARN")
        strict_code, strict_rep = self.run_cli_json(
            "crack", "simulate", "--spec", str(spec_path), "--turns", "2", "--driver", str(unfired_path), "--strict"
        )
        self.assertEqual(strict_code, 1)
        self.assertFalse(strict_rep["ok"])

        # Ghost inline image ref: HARD FAIL
        ghost_img = [{"user": "확인", "assistant": "장면을 넘긴다 ![x](ghost_cut.webp)"}]
        ghost_img_path = write_json(self.tmp / "ghost_img.json", ghost_img)
        code, rep = self.run_cli_json("crack", "simulate", "--spec", str(spec_path), "--turns", "1", "--driver", str(ghost_img_path))
        self.assertEqual(code, 1)
        self.assertEqual(rep["checks"]["image_triggers"]["status"], "FAIL")

        # Keywordbook simultaneous active cap overflow: HARD FAIL
        overflow_spec = load_spec()
        overflow_spec["keywordbook"].extend(
            {"name": f"단서{i}", "keywords": ["밤안개"], "prompt": f"메모 {i}"} for i in range(4)
        )
        ov_path = write_json(self.tmp / "ov.json", overflow_spec)
        ov_driver = write_json(self.tmp / "ov_driver.json", [
            {"user": "밤안개가 짙다", "assistant": "무진이 밧줄을 내려놓았다. [무진_밧줄]"}
        ])
        code, rep = self.run_cli_json("crack", "simulate", "--spec", str(ov_path), "--turns", "1", "--driver", str(ov_driver))
        self.assertEqual(code, 1)
        self.assertEqual(rep["checks"]["image_triggers"]["status"], "FAIL")

        # 0 non-cover/non-ending cuts: INFO/PASS (exit 0)
        no_cuts = load_spec()
        no_cuts["media_matrix"]["cuts"] = [{"asset_id": "cover", "kind": "cover"}]
        nc_path = write_json(self.tmp / "no_cuts.json", no_cuts)
        code, rep = self.run_cli_json("crack", "simulate", "--spec", str(nc_path), "--turns", "5")
        self.assertEqual(code, 0, rep)
        self.assertEqual((rep["checks"]["image_triggers"]["status"], rep["checks"]["image_triggers"]["tag"]), ("PASS", "INFO"))

    def test_stat_ending_diagnostics_reachable_unreachable_and_invalid_ref(self) -> None:
        ok_spec = spec_with_stats_and_endings()
        ok_rep = crack.simulate_session(ok_spec, turns=8)
        self.assertTrue(ok_rep["ok"], ok_rep["errors"])
        self.assertEqual(ok_rep["checks"]["stat_ending_diagnostics"]["status"], "PASS")
        self.assertIn("end_truth", ok_rep["reachable_endings"])
        self.assertGreater(ok_rep["final_stats"]["trust"], 2)

        unreach_spec = spec_with_stats_and_endings(unreachable=True)
        unreach_path = write_json(self.tmp / "unreach.json", unreach_spec)
        code, rep = self.run_cli_json("crack", "simulate", "--spec", str(unreach_path), "--turns", "5")
        self.assertEqual(code, 0)
        self.assertEqual(rep["checks"]["stat_ending_diagnostics"]["status"], "WARN")
        self.assertEqual(rep["unreachable_endings"], ["end_truth"])
        strict_code, _ = self.run_cli_json("crack", "simulate", "--spec", str(unreach_path), "--turns", "5", "--strict")
        self.assertEqual(strict_code, 1)

        bad_spec = spec_with_stats_and_endings(invalid_ref=True)
        bad_path = write_json(self.tmp / "bad_ref.json", bad_spec)
        code, rep = self.run_cli_json("crack", "simulate", "--spec", str(bad_path), "--turns", "5")
        self.assertEqual(code, 1)
        self.assertEqual(rep["checks"]["stat_ending_diagnostics"]["status"], "FAIL")

    def test_input_errors_exit_2_and_callable_or_wrapped_json_driver(self) -> None:
        empty_starts = load_spec()
        empty_starts["start_settings"] = []
        empty_path = write_json(self.tmp / "empty_starts.json", empty_starts)
        self.assertEqual(self.run_cli("crack", "simulate", "--spec", str(empty_path))[0], 2)

        valid_path = write_json(self.tmp / "valid.json", load_spec())
        self.assertEqual(self.run_cli("crack", "simulate", "--spec", str(valid_path), "--start", "nonexistent")[0], 2)
        self.assertEqual(self.run_cli("crack", "simulate", "--spec", str(valid_path), "--turns", "0")[0], 2)
        self.assertEqual(self.run_cli("crack", "simulate", "--spec", str(valid_path), "--turns", "51")[0], 2)

        wrapped_driver = write_json(self.tmp / "wrapped.json", {
            "turns": [
                {"user": "무진에게 묻는다", "assistant": "무진이 젖은 밧줄을 흔들어 보인다. [무진_밧줄]"},
                {"user": "세영에게 묻는다", "assistant": "세영은 등대 시계를 가리키며 답한다. [등대_자정]"},
            ]
        })
        code, rep = self.run_cli_json(
            "crack", "simulate", "--spec", str(valid_path), "--turns", "2", "--driver", str(wrapped_driver)
        )
        self.assertEqual(code, 0, rep)
        self.assertEqual(rep["driver"], "json:wrapped.json")
        self.assertEqual(rep["turns_executed"], 2)

        def py_driver(turn_idx: int, state: dict) -> tuple[str, str]:
            return (f"질문 {turn_idx}", f"응답 {turn_idx}: 무진이 젖은 밧줄을 챙긴다. [무진_밧줄]" if turn_idx == 1
                    else f"응답 {turn_idx}: 세영이 출항 명단 {turn_idx}쪽을 펼친다.")

        py_rep = crack.simulate_session(load_spec(), turns=3, driver=py_driver)
        self.assertTrue(py_rep["ok"], py_rep["errors"])
        self.assertEqual((py_rep["driver"], py_rep["turns_executed"]), ("callable", 3))


if __name__ == "__main__":
    unittest.main()
