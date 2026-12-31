"""Discourse diagnostics, antithesis/script-line unification, crack_direct cards, and Korean drive-path leak checks."""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

from tests.base import MisenTestCase, ROOT

from misen import prose_discourse as pd
from misen import prose_lint as pl


def load_leak_gate():
    spec = importlib.util.spec_from_file_location("_script_leak_gate_ext", ROOT / "scripts" / "leak_gate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def gate_row(report: dict, gate_id: str) -> dict:
    return next(g for g in report["gates"] if g["id"] == gate_id)


def frags(*parts: str) -> str:
    return "".join(parts)


class FocalSubjectDispersionTests(MisenTestCase):
    def test_korean_pro_drop_and_somatic_anchoring_do_not_warn(self) -> None:
        text = (
            "고개를 숙였다. 문을 조용히 닫았다. 다시 걸음을 옮겼다.\n"
            "손끝이 가늘게 떨렸다. 시선이 바닥으로 내려갔다. 목소리가 낮게 갈라졌다.\n"
            "호흡이 거칠어졌다. 어깨가 뻣뻣하게 굳었다. 입술이 마르며 붙었다.\n"
        )
        report = pl.analyze_prose(text, label="pro_drop")
        row = gate_row(report, "focal_subject_dispersion")
        self.assertIn(row["status"], ("PASS", "SKIP"))
        self.assertFalse(report["metrics"]["focal_subject_dispersion"]["dispersed"])
        self.assertGreaterEqual(report["metrics"]["focal_subject_dispersion"]["exempt_somatic_count"], 5)
        self.assertGreaterEqual(report["metrics"]["focal_subject_dispersion"]["exempt_pro_drop_count"], 3)

    def test_declared_props_are_exempt_from_dispersion(self) -> None:
        cards = {
            "scenes": [
                {
                    "id": "S01",
                    "props_used": ["열쇠", "찻잔"],
                    "props_in_reach": ["장부", "젖은 밧줄"],
                }
            ]
        }
        text = (
            "열쇠가 바닥으로 떨어졌다.\n"
            "찻잔이 탁자 끝에서 흔들렸다.\n"
            "장부가 반쯤 펼쳐져 있었다.\n"
            "젖은 밧줄이 문턱에 걸렸다.\n"
            "민수는 한 걸음 뒤로 물러났다.\n"
            "민수는 숨을 고르며 창을 보았다.\n"
        )
        report = pl.analyze_prose(text, cards=cards, label="props")
        fsd = report["metrics"]["focal_subject_dispersion"]
        self.assertFalse(fsd["dispersed"])
        self.assertGreaterEqual(fsd["exempt_prop_count"], 4)
        self.assertEqual(fsd["explicit_subject_count"], 2)

    def test_four_equal_entity_subjects_trigger_cal_warn_with_spans(self) -> None:
        text = (
            "민수는 창문을 닫았다.\n"
            "지연은 서류를 펼쳤다.\n"
            "현우는 전화기를 들었다.\n"
            "도윤은 시계를 내려다보았다.\n"
            "팀장은 회의실로 걸어 들어갔다.\n"
            "경비는 복도 끝에서 멈췄다.\n"
        )
        report = pl.analyze_prose(text, label="dispersed")
        row = gate_row(report, "focal_subject_dispersion")
        self.assertEqual((row["status"], row["tag"]), ("WARN", "CAL"))
        self.assertTrue(row.get("spans"))
        fsd = report["metrics"]["focal_subject_dispersion"]
        self.assertEqual(fsd["distinct_subjects"], 6)
        self.assertLess(fsd["max_share"], 0.34)
        self.assertTrue(report["ok"], "CAL warning must not hard-fail default run")


class AntithesisAndDriftUnificationTests(MisenTestCase):
    def test_additive_and_quoted_conversational_frames_are_not_flagged(self) -> None:
        text = (
            "그는 늦었을 뿐 아니라 서류도 챙기지 않았다.\n"
            "비바람은 강했을 뿐만 아니라 밤새 이어졌다.\n"
            "\"그게 아니라 나는 정말 몰랐어.\"\n"
            "민수: \"그게 아니라 내가 먼저 도착했어.\"\n"
            "<!-- 단순한 실수가 아니라 계획이었다. 단순한 오해가 아니라 거래였다. -->\n"
        )
        lint_res = pl.lint_korean_fiction_prose(text, label="non_fp")
        self.assertEqual(lint_res["antithesis_count"], 0)
        self.assertEqual(lint_res["fiction_slop_hits"], [])
        self.assertEqual(pl.ANTITHESIS_RE.findall("뿐 아니라 뿐만 아니라 뿐만이 아니라"), [])
        self.assertEqual(pl.ANTITHESIS_RE.findall("그게 아니라 이게 아니라 저게 아니라"), [])

    def test_genuine_contrast_frames_are_caught(self) -> None:
        text = (
            "그것은 단순한 실수가 아니라 계획이었다.\n"
            "그 침묵은 우연이 아니라 선택이었다.\n"
        )
        lint_res = pl.lint_korean_fiction_prose(text, label="contrast")
        self.assertGreaterEqual(lint_res["antithesis_count"], 2)
        self.assertTrue(any("C-8" in w for w in lint_res["warnings"]))

        analyze_res = pl.analyze_prose(text, label="contrast")
        overlay = analyze_res["metrics"]["humanize_fiction_overlay"]
        self.assertGreaterEqual(overlay["non_exempt_markers"]["C-8"], 2)

    def test_script_line_dialogue_is_stripped_in_both_analyzers(self) -> None:
        text = (
            "민수: 그게 아니라 복잡한 감정이 밀려왔다.\n"
            "지연: 공기가 얼어붙었다.\n"
            "창밖으로 빗방울이 하나씩 떨어졌다.\n"
        )
        lint_res = pl.lint_korean_fiction_prose(text, label="script")
        self.assertEqual(lint_res["fiction_slop_hits"], [])
        self.assertEqual(lint_res["sentence_count"], 1)
        doc = pl.prepare_text(text)
        self.assertEqual(len(doc["dialogue"]), 2)
        self.assertEqual(len(doc["sentences"]), 1)

    def test_fiction_exemption_notes_match_advisor_and_style_tags(self) -> None:
        self.assertEqual(pl.THRESHOLD_TAGS["sentence_char_cv_min"], "ADVISOR")
        self.assertEqual(pl.THRESHOLD_TAGS["voice_attribution_min"], "ADVISOR")
        self.assertEqual(pl.THRESHOLD_TAGS["corner_pressure_scenes_min"], "ADVISOR")
        self.assertEqual(pl.THRESHOLD_TAGS["ending_3streak_max"], "STYLE")
        self.assertIn("ADVISOR", pl.FICTION_EXEMPTION_NOTES["E-1"])
        self.assertIn("STYLE", pl.FICTION_EXEMPTION_NOTES["E-2"])
        self.assertNotIn("HARD", pl.FICTION_EXEMPTION_NOTES["E-1"])
        self.assertNotIn("HARD", pl.FICTION_EXEMPTION_NOTES["E-2"])

    def test_advisor_warnings_remain_non_blocking_under_strict_style_while_ai_slop_hard_gates(self) -> None:
        flat_prose = (
            "복도 끝 형광등이 깜박이며 바닥을 비췄다.\n"
            "사무실 문틈으로 찬 바람이 조용한 복도로 스며들었다.\n"
            "책상 위 시계 초침이 똑같은 간격으로 울렸다.\n"
            "창틀에 고인 빗물이 유리창을 느리게 훑어 내렸다.\n"
            "계단 모서리 앞에서 젖은 발자국이 그대로 멈췄다.\n"
            "누군가 남긴 서류 봉투가 서랍 옆에 놓여 남았다.\n"
        )
        rep = pl.analyze_prose(flat_prose, label="advisor_only", strict_style=True)
        cv_row = gate_row(rep, "sentence_char_cv")
        self.assertEqual((cv_row["status"], cv_row["tag"]), ("WARN", "ADVISOR"))
        self.assertTrue(rep["ok"], "ADVISOR warnings must not block even with --strict-style")

        slop_text = "복잡한 감정이 밀려왔다. 공기가 얼어붙었다.\n"
        slop_rep = pl.analyze_prose(slop_text, label="slop_strict", strict_style=True)
        self.assertFalse(slop_rep["ok"])
        self.assertEqual(gate_row(slop_rep, "humanize_nonexempt_markers")["status"], "FAIL")

        cards = {
            "scenes": [
                {
                    "id": "S01",
                    "submerged_facts": [{"fact": "비밀 거래", "forbidden_surface_phrases": ["비밀 거래"]}],
                    "dialogue": {"taboo_terms": ["금기"]},
                }
            ]
        }
        leak_rep = pl.analyze_prose('민수: "비밀 거래 이야기는 금기야."', cards=cards, label="leak")
        self.assertFalse(leak_rep["ok"])
        self.assertEqual(gate_row(leak_rep, "submerged_fact_leaks")["status"], "FAIL")
        self.assertEqual(gate_row(leak_rep, "taboo_term_hits")["status"], "FAIL")

    def test_thriller_genre_keys_match_genres_json_exactly(self) -> None:
        genres = pl.load_genre_profiles()
        thriller = genres["profiles"]["thriller"]["thresholds"]
        for key, value in thriller.items():
            self.assertEqual(pl.DEFAULT_THRESHOLDS[key], value, key)


class ParagraphCadenceUniformityTests(MisenTestCase):
    def test_five_uniform_narration_paragraphs_warn(self) -> None:
        paragraphs = [
            "복도 끝 형광등이 깜박이며 바닥에 옅은 그림자를 길게 드리웠다.",
            "사무실 문틈으로 식은 커피 냄새와 종이 먼지가 조용히 새어 나왔다.",
            "책상 위 시계 초침이 규칙적인 간격으로 정적을 얇게 잘라 내었다.",
            "창틀에 고인 빗물이 바람이 스칠 때마다 유리창을 느리게 훑었다.",
            "누군가 남긴 발자국이 계단 모서리 앞에서 흐릿하게 끊어져 있었다.",
        ]
        text = "\n\n".join(paragraphs)
        report = pl.analyze_prose(text, label="uniform")
        row = gate_row(report, "paragraph_cadence_uniformity")
        self.assertEqual((row["status"], row["tag"]), ("WARN", "CAL"))
        self.assertTrue(row.get("spans"))
        self.assertLess(report["metrics"]["paragraph_cadence_uniformity"]["min_run_cv"], 0.14)

    def test_varied_paragraph_lengths_pass(self) -> None:
        paragraphs = [
            "멈췄다.",
            "긴 복도 끝에서 문이 천천히 열리더니 찬 공기와 젖은 흙냄새가 한꺼번에 밀려 들어와 발밑의 종이를 흩뜨렸다.",
            "그는 숨을 삼켰다.",
            "벽에 걸린 낡은 사진 속 인물들이 희미한 비상등 아래에서 서로 다른 방향을 바라보며 무표정하게 서 있었다.",
            "곧장 돌아섰다.",
        ]
        report = pl.analyze_prose("\n\n".join(paragraphs), label="varied")
        row = gate_row(report, "paragraph_cadence_uniformity")
        self.assertEqual(row["status"], "PASS")


class PresentCastDialogueLeakTests(MisenTestCase):
    def _cards(self, *, locked: bool) -> dict:
        return {
            "cast": [
                {"id": "c1", "name": "민수", "aliases": ["팀장"]},
                {"id": "c2", "name": "지연"},
                {"id": "c3", "name": "철수"},
            ],
            "present_cast_locked": locked,
            "scenes": [
                {"id": "S01", "present_cast": ["민수", "지연"]},
            ],
        }

    def test_absent_speaker_caught_hard_when_locked_and_warn_when_unlocked(self) -> None:
        text = (
            "<!-- scene: S01 -->\n"
            "**팀장** | \"일정은 그대로 간다.\"\n"
            "**철수** | \"나도 같이 들어가겠어.\"\n"
        )
        hard_report = pl.analyze_prose(text, cards=self._cards(locked=True), label="locked_leak")
        row = gate_row(hard_report, "present_cast_dialogue_leak")
        self.assertEqual((row["status"], row["tag"]), ("FAIL", "HARD"))
        self.assertFalse(hard_report["ok"])
        self.assertEqual([item["speaker"] for item in hard_report["metrics"]["present_cast_dialogue_leak"]["leaks"]], ["철수"])

        soft_report = pl.analyze_prose(text, cards=self._cards(locked=False), label="soft_leak")
        soft_row = gate_row(soft_report, "present_cast_dialogue_leak")
        self.assertEqual((soft_row["status"], soft_row["tag"]), ("WARN", "CAL"))
        self.assertTrue(soft_report["ok"])

    def test_narration_mentions_and_flashback_dialogue_are_not_flagged(self) -> None:
        text = (
            "<!-- scene: S01 -->\n"
            "민수는 어제 철수가 떠났다는 소문을 떠올렸다.\n"
            "민수가 말했다. \"철수가 내일 연락한다더라.\"\n"
            "<!-- flashback -->\n"
            "**철수** | \"그건 내가 맡아 둘게.\"\n"
            "<!-- /flashback -->\n"
            "지연: [회상] 철수가 남긴 마지막 말이었다.\n"
        )
        report = pl.analyze_prose(text, cards=self._cards(locked=True), label="mentions_ok")
        row = gate_row(report, "present_cast_dialogue_leak")
        self.assertEqual(row["status"], "PASS")
        self.assertEqual(report["metrics"]["present_cast_dialogue_leak"]["leaks"], [])

    def test_direct_speech_tag_by_absent_cast_member_is_caught(self) -> None:
        text = (
            "<!-- scene: S01 -->\n"
            "철수가 낮게 말했다. \"늦어서 미안하다.\"\n"
        )
        res = pd.present_cast_dialogue_leak(text, self._cards(locked=True))
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "FAIL")
        self.assertEqual([item["speaker"] for item in res["leaks"]], ["철수"])


class CrackDirectCardsTests(MisenTestCase):
    def test_crack_direct_evaluates_cast_and_interlock_without_novel_gates(self) -> None:
        cards = {
            "schema": "scene_cards/1",
            "mode": "crack_direct",
            "scenes": [
                {
                    "id": "B01",
                    "present_cast": ["민수", "지연"],
                    "resolution_trigger": "봉투 개봉",
                },
                {
                    "id": "B02",
                    "present_cast": ["민수"],
                    "inciting_event": "봉투 개봉 직후의 추궁",
                    "climax": True,
                },
            ],
        }
        report = pl.lint_cards(cards)
        self.assertTrue(report["ok"], report["s1_issues"])
        ids = {g["id"] for g in report["gates"]}
        self.assertEqual(ids, {"M4.present_cast_types", "M2.interlocking_order"})
        self.assertEqual(gate_row(report, "M4.present_cast_types")["status"], "PASS")
        self.assertEqual(gate_row(report, "M2.interlocking_order")["status"], "PASS")

    def test_crack_direct_rejects_bad_present_cast_and_broken_interlock(self) -> None:
        bad_cards = {
            "schema": "scene_cards/1",
            "mode": "crack_direct",
            "scenes": [
                {"id": "B01", "present_cast": ["민수", 42], "resolution_trigger": "봉투 개봉"},
                {"id": "B02", "present_cast": [], "inciting_event": "전혀 다른 골목의 추격"},
            ],
        }
        report = pl.lint_cards(bad_cards)
        self.assertFalse(report["ok"])
        self.assertEqual(gate_row(report, "M4.present_cast_types")["status"], "FAIL")
        self.assertEqual(gate_row(report, "M2.interlocking_order")["status"], "FAIL")


class KoreanDrivePathLeakGateTests(MisenTestCase):
    def test_korean_windows_drive_paths_are_detected_and_placeholders_stay_clean(self) -> None:
        lg = load_leak_gate()
        denylist = lg.Denylist()
        ko_bs = frags("Z", ":\\", "테스트폴더", "\\", "원고.txt")
        ko_fs = frags("Z", ":/", "문서보관", "/", "초고.md")
        placeholder = frags("C", ":\\", "Users", "\\", "<name>", "\\", "a.txt")
        placeholder_env = frags("D", ":\\", "%USERNAME%", "\\", "a.txt")

        hits_bs = list(lg.text_findings(ko_bs, denylist))
        hits_fs = list(lg.text_findings(ko_fs, denylist))
        self.assertTrue(any(rule == "windows_drive_path" for rule, _ in hits_bs), hits_bs)
        self.assertTrue(any(rule == "windows_drive_path" for rule, _ in hits_fs), hits_fs)
        self.assertEqual(list(lg.text_findings(placeholder, denylist)), [])
        self.assertEqual(list(lg.text_findings(placeholder_env, denylist)), [])
        self.assertEqual(list(lg.text_findings("https://example.com/a/b", denylist)), [])


class SlopAndTranslationeseHardGateTests(MisenTestCase):
    def test_analyze_prose_hard_fails_ai_slop_and_translationese_without_strict_style(self) -> None:
        slop_text = (
            "복잡한 감정이 밀려왔다. 공기가 얼어붙었다. 눈동자가 미세하게 흔들렸다.\n"
            "문이 열리자 복도 끝의 그림자가 천천히 사라져 갔다.\n"
        )
        slop_report = pl.analyze_prose(slop_text, label="ai_slop")
        self.assertFalse(slop_report["ok"], slop_report["gates"])
        slop_gate = gate_row(slop_report, "humanize_nonexempt_markers")
        self.assertEqual((slop_gate["status"], slop_gate["tag"]), ("FAIL", "HARD"))

        slop_path = self.tmp / "slop.md"
        slop_path.write_text(slop_text, encoding="utf-8")
        cli_code, cli_report = self.run_cli_json("prose", "prose", str(slop_path))
        self.assertEqual(cli_code, 1)
        self.assertFalse(cli_report["ok"])

        trans_text = (
            "규정에 의해 출입이 통제되었고 보고서를 통해 문제가 확인되었다.\n"
            "현장에 대한 조사는 어둠의 그림자의 끝자락 아래에서 이어졌다.\n"
        )
        trans_report = pl.analyze_prose(trans_text, label="translationese")
        self.assertFalse(trans_report["ok"], trans_report["gates"])
        trans_gate = gate_row(trans_report, "humanize_translationese_per_2k")
        self.assertEqual((trans_gate["status"], trans_gate["tag"]), ("FAIL", "HARD"))

        e1_long = (
            "겨울 오후의 부두는 비어 있었고 물때가 빠진 갯벌 위로 녹슨 사슬이 길게 누워 있었는데, "
            "그 끝에 매달린 부표 하나가 바람이 불 때마다 마른 소리를 내며 제 그림자를 갯벌에 천천히 긁고 지나갔다.\n"
            "노인은 사슬을 밟지 않으려고 돌아서 걸었다.\n"
            "찻집 문이 열리자 김이 한 줄 풀려 나왔다. 아무도 인사하지 않았다.\n"
        )
        e1_report = pl.analyze_prose(e1_long, label="e1_long")
        self.assertTrue(e1_report["ok"], e1_report["s1_issues"])
        self.assertGreaterEqual(e1_report["metrics"]["e1_exempt_long_sentences"], 1)


if __name__ == "__main__":
    unittest.main()
