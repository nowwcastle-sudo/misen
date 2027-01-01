"""Prose genre tiers, four-pass revision gates and the novel / crack release targets, on synthetic inputs only."""
from __future__ import annotations

import copy
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.base import MisenTestCase

from misen import project_state, rig as rigmod
from misen import prose_lint as pl
from misen.targets import crack, novel

EXAMPLE_NAME = ("profiles", "examples", "two_scene_dual_example.json")
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
WEBP_BYTES = b"RIFF\x1c\x00\x00\x00WEBPVP8L" + b"\x00" * 16
SYNTHETIC_PAGE_IDS = tuple(f"00000000-0000-4000-8000-00000000000{n}" for n in range(1, 4))

FILLER = "그는 그것을 매우 깊이 느꼈다. 그는 무엇인가를 알았다고 생각했다. 그는 정말로 아주 많이 두려운 마음이 들었다고 느꼈다. "

LITERARY_PASSAGES = {
    "g1.md": (
        "겨울 오후의 부두는 비어 있었고 물때가 빠진 갯벌 위로 녹슨 사슬이 길게 누워 있었는데, 그 끝에 매달린 부표 하나가 "
        "바람이 불 때마다 마른 소리를 내며 제 그림자를 갯벌에 천천히 긁고 지나갔다.\n"
        "노인은 사슬을 밟지 않으려고 돌아서 걸었다.\n"
        "찻집 문이 열리자 김이 한 줄 풀려 나왔다. 아무도 인사하지 않았다.\n"
    ),
    "g2.md": (
        "어머니의 장독대에는 뚜껑이 하나 모자랐다. 봄이 되도록 아무도 그 자리를 채우지 않았고, 비 오는 날이면 빈 항아리에 "
        "고인 물이 처마 끝의 소리를 그대로 받아 적었다.\n"
        "나는 빗물을 따라 내지 않았다.\n"
        "저녁 상에는 숟가락이 둘 놓였다.\n"
    ),
    "g3.md": (
        "버스는 종점에서 오래 서 있었다. 운전사가 모자를 벗어 무릎에 얹자 차창에 맺힌 입김이 천천히 아래로 흘렀다.\n"
        "여자는 가방끈을 두 번 고쳐 멨다.\n"
        "내릴 곳은 이미 지나 있었다. 그래도 그녀는 벨을 누르지 않았다.\n"
    ),
}
SLOPPY_PASSAGE = (
    "그는 정말 매우 아주 너무 몹시 깊이 느꼈다. 그는 무엇인가를 알았다고 생각했다. 그는 정말 매우 아주 두려웠다고 느꼈다. "
    "그는 몹시 깊이 슬프다고 생각했다. 그는 정말 매우 아주 너무 많이 기뻤다고 느꼈다. 그는 모든 것을 깨달았다고 생각했다.\n"
)
SLOP_TELLS = "복잡한 감정이 밀려왔다. 공기가 얼어붙었다. 눈동자가 미세하게 흔들렸다.\n"
SEQUEL_LEAK = "\n배 이름을 적으면 뱃삯을 대신 갚아 준 사람이 내일 항만에 묶인다."
FORK_CHOICE_LEAK = "\n빈칸에 무진의 배 이름을 적고 펜을 내려놓는다"


def load_example() -> dict:
    return copy.deepcopy(rigmod.read_resource_json(*EXAMPLE_NAME))


def write_json(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def scene_bodies(example: dict) -> dict[str, str]:
    return novel.split_manuscript(example["novel_excerpt"])


def gate_row(report: dict, gate_id: str) -> dict:
    return next(g for g in report["gates"] if g["id"] == gate_id)


def failed_gates(report: dict) -> set[str]:
    return {g["id"] for g in report["gates"] if g["status"] == "FAIL"}


def replace_everywhere(package: dict, old: str, new: str) -> dict:
    return json.loads(json.dumps(package, ensure_ascii=False).replace(old, new))


class ExampleMixin:
    """Stages the packaged two-scene example as project files."""

    def stage_example(self, name: str = "work") -> tuple[Path, dict]:
        example = load_example()
        root = self.tmp / name
        write_json(root / "scene_cards.json", example["scene_cards"])
        write_json(root / "crack_package.json", example["crack_package"])
        (root / "manuscript.md").write_text(example["novel_excerpt"], encoding="utf-8")
        for location, layout in example["stage"].items():
            write_json(root / "stage" / location / "layout.json", layout)
        return root, example


def thin_cards(example: dict, vectors: tuple[str, ...]) -> dict:
    """The example reduced to one conflict per scene and the given corner attack vectors."""
    cards = copy.deepcopy(example["scene_cards"])
    for scene in cards["scenes"]:
        scene["conflicts"] = scene["conflicts"][:1]
    cards["corners"] = cards["corners"][:len(vectors)]
    for corner, vector in zip(cards["corners"], vectors):
        corner["attack_vector"] = vector
    return cards


class GenreTierTests(MisenTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.example = load_example()

    def lint(self, cards: dict, genre: str | None = None) -> dict:
        return pl.lint_cards(cards, genre_profile=genre)

    def test_packaged_example_passes_all_three_genres(self) -> None:
        for genre in ("thriller", "romance", "literary"):
            with self.subTest(genre=genre):
                report = self.lint(self.example["scene_cards"], genre)
                self.assertTrue(report["ok"], report["s1_issues"])
                self.assertEqual(report["metrics"]["genre_profile"], genre)

    def test_conflict_floor_follows_the_genre(self) -> None:
        cards = thin_cards(self.example, ("exploit", "tempt"))
        self.assertFalse(self.lint(cards, "thriller")["ok"])
        for genre in ("romance", "literary"):
            with self.subTest(genre=genre):
                report = self.lint(cards, genre)
                self.assertTrue(report["ok"], report["s1_issues"])
                self.assertEqual(gate_row(report, "M3.conflicts_target")["status"], "WARN")

    def test_four_corner_vector_floor_follows_the_genre(self) -> None:
        cards = thin_cards(self.example, ("exploit",))
        thriller = self.lint(cards, "thriller")
        self.assertFalse(thriller["ok"])
        self.assertEqual((gate_row(thriller, "M1.four_corner_coverage")["status"],
                          gate_row(thriller, "M1.four_corner_coverage")["tag"]), ("WARN", "ADVISOR"))
        romance = self.lint(cards, "romance")
        self.assertTrue(romance["ok"], romance["s1_issues"])
        self.assertEqual((gate_row(romance, "M1.four_corner_coverage")["status"],
                          gate_row(romance, "M1.four_corner_coverage")["tag"]), ("WARN", "ADVISOR"))
        self.assertEqual(gate_row(romance, "M1.four_corner_target")["status"], "WARN")
        report = self.lint(cards, "literary")
        self.assertTrue(report["ok"], report["s1_issues"])
        self.assertEqual(gate_row(report, "M1.four_corner_coverage")["status"], "PASS")
        self.assertEqual(gate_row(report, "M1.four_corner_target")["status"], "WARN")

    def test_everyday_goal_license_is_a_genre_choice(self) -> None:
        cards = copy.deepcopy(self.example["scene_cards"])
        cards["scenes"][1]["goal"] = "분위기를 풀며 쉬어 간다"
        thriller = self.lint(cards, "thriller")
        self.assertEqual(gate_row(thriller, "M3.smalltalk_goal_license")["status"], "FAIL")
        romance = self.lint(cards, "romance")
        self.assertEqual(gate_row(romance, "M3.smalltalk_goal_license")["status"], "PASS")

    def test_cards_genre_is_used_and_cli_value_wins(self) -> None:
        cards = thin_cards(self.example, ("exploit", "tempt"))
        cards["genre_profile"] = "literary"
        self.assertTrue(self.lint(cards)["ok"])
        self.assertFalse(self.lint(cards, "thriller")["ok"])
        cards.pop("genre_profile")
        self.assertFalse(self.lint(cards)["ok"], "no genre anywhere selects the default thriller floors")

    def test_cli_genre_profile_overrides_the_cards(self) -> None:
        cards = thin_cards(self.example, ("exploit", "tempt"))
        path = write_json(self.tmp / "cards.json", cards)
        self.assertEqual(self.run_cli("prose", "cards", str(path), "--genre-profile", "thriller")[0], 1)
        self.assertEqual(self.run_cli("prose", "cards", str(path), "--genre-profile", "romance")[0], 0)

    def test_tier1_invariants_hold_in_every_genre(self) -> None:
        cards = copy.deepcopy(self.example["scene_cards"])
        cards["scenes"][1]["causal_link_from_prev"] = "and_then"
        for genre in ("thriller", "romance", "literary"):
            with self.subTest(genre=genre):
                self.assertFalse(self.lint(cards, genre)["ok"])

    def test_unknown_genre_is_an_input_error(self) -> None:
        with self.assertRaises(ValueError):
            self.lint(self.example["scene_cards"], "western")
        path = write_json(self.tmp / "cards.json", self.example["scene_cards"])
        self.assertEqual(self.run_cli("prose", "cards", str(path), "--genre-profile", "western")[0], 2)


class LiteraryExemptionTests(MisenTestCase):
    def golden_dir(self, passages: dict[str, str]) -> Path:
        root = self.tmp / "golden"
        root.mkdir()
        for name, text in passages.items():
            (root / name).write_text(text, encoding="utf-8")
        return root

    def test_synthetic_literary_passages_have_no_false_positives(self) -> None:
        report = pl.calibrate(self.golden_dir(LITERARY_PASSAGES))
        self.assertTrue(report["ok"], report["false_positive_by_gate"])
        self.assertEqual(report["false_positive_count"], 0)

    def test_long_sentence_is_exempt_not_failed(self) -> None:
        result = pl.analyze_prose(LITERARY_PASSAGES["g1.md"], label="g1")
        self.assertTrue(result["ok"], [g["id"] for g in result["gates"] if g["status"] == "FAIL"])
        self.assertGreaterEqual(result["metrics"]["e1_exempt_long_sentences"], 1)

    def test_style_signals_are_warn_by_default_and_hard_under_strict_style(self) -> None:
        folder = self.golden_dir({"sloppy.md": SLOPPY_PASSAGE})
        relaxed = pl.calibrate(folder)
        self.assertEqual(relaxed["false_positive_count"], 0)
        self.assertTrue(relaxed["style_warn_by_gate"])
        strict = pl.calibrate(folder, strict_style=True)
        self.assertGreaterEqual(strict["false_positive_count"], 1)

    def test_explain_thresholds_lists_the_genre_tiers_and_crack_limits(self) -> None:
        code, data = self.run_cli_json("crack", "explain-thresholds", "--json", "--genre-profile", "literary")
        self.assertEqual(code, 0)
        self.assertEqual(data["genre_profiles"]["active"], "literary")
        self.assertEqual(data["platform_profile"]["limits"]["prompt_max_utf16"], 5000)
        self.assertEqual(data["platform_profile"]["profile_id"], "crack_wrtn_ai")


class FourPassReviseTests(MisenTestCase):
    def setUp(self) -> None:
        super().setUp()
        example = load_example()
        self.cards = example["scene_cards"]
        self.after = scene_bodies(example)["S01"].replace("<!-- sequel -->", "").replace("<!-- /sequel -->", "").strip()
        self.before = FILLER * 3 + self.after + "\n" + FILLER * 2

    def gate(self, report: dict, gate_id: str) -> dict:
        return gate_row(report, gate_id)

    def test_pass1_requires_the_minimum_cut(self) -> None:
        good = pl.revise_gate(self.before, self.after, 1, self.cards)
        self.assertTrue(good["ok"], good["s1_issues"])
        self.assertGreaterEqual(good["metrics"]["cut_ratio_chars"], 0.1)
        uncut = pl.revise_gate(self.before, self.before, 1, self.cards)
        self.assertEqual(self.gate(uncut, "pass1_cut_ratio")["status"], "FAIL")

    def test_pass1_cut_ratio_is_adjustable(self) -> None:
        self.assertFalse(pl.revise_gate(self.before, self.before, 1, self.cards)["ok"])
        self.assertTrue(pl.revise_gate(self.before, self.before, 1, self.cards, min_cut_ratio=0.0)["ok"])

    def test_pass1_runs_the_structural_audit(self) -> None:
        broken = copy.deepcopy(self.cards)
        broken["scenes"][1]["causal_link_from_prev"] = "and_then"
        report = pl.revise_gate(self.before, self.after, 1, broken)
        self.assertEqual(self.gate(report, "pass1_causal_jeon_audit")["status"], "FAIL")

    def test_pass2_blocks_submerged_fact_leaks(self) -> None:
        leaked = self.after + '\n"그날 암초를 긁었지."\n'
        report = pl.revise_gate(self.before, leaked, 2, self.cards)
        self.assertEqual(self.gate(report, "pass2_submerged_fact_leaks")["status"], "FAIL")
        self.assertTrue(pl.revise_gate(self.before, self.after, 2, self.cards)["ok"])

    def test_pass3_blocks_ledger_loss_and_keeps_style_a_warning(self) -> None:
        renamed = self.after.replace("젖은 밧줄", "마른 줄")
        lost = pl.revise_gate(self.before, renamed, 3, self.cards)
        self.assertEqual(self.gate(lost, "ledger_tokens_survival")["status"], "FAIL")
        noisy = pl.revise_gate(self.before, FILLER * 6 + self.after, 3, self.cards)
        self.assertEqual(self.gate(noisy, "pass3_filter_verbs")["status"], "WARN")
        strict = pl.revise_gate(self.before, FILLER * 6 + self.after, 3, self.cards, strict_style=True)
        self.assertEqual(self.gate(strict, "pass3_filter_verbs")["status"], "FAIL")

    def test_pass4_reports_rhythm_and_exempt_long_sentences(self) -> None:
        report = pl.revise_gate(self.before, self.after, 4, self.cards)
        self.assertTrue(report["ok"], report["s1_issues"])
        ids = {g["id"] for g in report["gates"]}
        self.assertLessEqual({"pass4_cv_floor", "pass4_cv_collapse", "pass4_e1_long_sentence_exempt"}, ids)

    def test_only_passes_one_to_four_exist(self) -> None:
        for bad in (0, 5):
            with self.subTest(pass_no=bad), self.assertRaises(ValueError):
                pl.revise_gate(self.before, self.after, bad, self.cards)

    def test_cli_revise_gate_exit_codes(self) -> None:
        before = self.tmp / "before.md"
        after = self.tmp / "after.md"
        before.write_text(self.before, encoding="utf-8")
        after.write_text(self.after, encoding="utf-8")
        cards = write_json(self.tmp / "cards.json", self.cards)
        base = ("prose", "revise-gate", "--before", str(before), "--after", str(after), "--cards", str(cards))
        self.assertEqual(self.run_cli(*base, "--pass", "1")[0], 0)
        self.assertEqual(self.run_cli("prose", "revise-gate", "--before", str(before), "--after", str(before),
                                      "--cards", str(cards), "--pass", "1")[0], 1)
        self.assertEqual(self.run_cli(*base, "--pass", "9")[0], 2)


class NovelTargetTests(ExampleMixin, MisenTestCase):
    def test_compile_from_a_manuscript(self) -> None:
        root, example = self.stage_example()
        out = root / "novel.md"
        code, report = self.run_cli_json("novel", "compile", "--cards", str(root / "scene_cards.json"),
                                         "--manuscript", str(root / "manuscript.md"), "--title", "등대 일지", "--out", str(out))
        self.assertEqual(code, 0, report)
        text = out.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# 등대 일지"))
        self.assertLess(text.index("젖은 밧줄 한 사리"), text.index("해치 턱에"))
        self.assertNotIn("<!--", text)
        self.assertEqual([row["id"] for row in report["scenes"]], ["S01", "S02"])

    def test_missing_scene_exits_three_and_writes_nothing(self) -> None:
        root, example = self.stage_example()
        partial = root / "partial.md"
        partial.write_text("<!-- scene: S01 -->\n" + scene_bodies(example)["S01"], encoding="utf-8")
        out = root / "novel.md"
        code, report = self.run_cli_json("novel", "compile", "--cards", str(root / "scene_cards.json"),
                                         "--manuscript", str(partial), "--out", str(out))
        self.assertEqual(code, 3)
        self.assertEqual(report["missing"], ["S02"])
        self.assertFalse(out.exists())

    def test_compile_requires_a_source(self) -> None:
        root, _ = self.stage_example()
        code, _out, _err = self.run_cli("novel", "compile", "--cards", str(root / "scene_cards.json"),
                                        "--out", str(root / "n.md"))
        self.assertEqual(code, 2)

    def test_chapters_set_the_order_and_crack_only_scenes_are_left_out(self) -> None:
        _, example = self.stage_example()
        cards = example["scene_cards"]
        cards["chapters"] = [{"id": "ch2", "title": "둘째", "scene_ids": ["S02"]},
                             {"id": "ch1", "title": "첫째", "scene_ids": ["S01"]}]
        texts = {sid: {"text": body, "sha256": "0" * 64, "source": "test"} for sid, body in scene_bodies(example).items()}
        report, markdown = novel.compile_novel(cards, texts, "책")
        self.assertTrue(report["ok"])
        self.assertLess(markdown.index("## 둘째"), markdown.index("## 첫째"))
        cards["scenes"][1]["scope"] = "crack_only"
        report, markdown = novel.compile_novel(cards, {"S01": texts["S01"]}, "책")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["excluded"], ["S02"])

    def test_compile_from_ledger_objects_checks_the_hash(self) -> None:
        root, example = self.stage_example()
        project_state.init_project(root, "lighthouse")
        objects = []
        for sid, body in scene_bodies(example).items():
            path = root / "objects" / f"{sid}.md"
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(body.encode("utf-8"))
            project_state.approve_beat(root, sid, "prose", path)
            objects.append({"beat_id": sid, "kind": "prose", "object_path": str(path),
                            "sha256": rigmod.sha256_bytes(body.encode("utf-8"))})
        texts = novel.approved_scene_texts(root)
        report, markdown = novel.compile_novel(example["scene_cards"], texts, "책")
        self.assertTrue(report["ok"])
        self.assertEqual(report["scenes"][0]["source"], "ledger")
        Path(objects[0]["object_path"]).write_bytes(b"tampered")
        with self.assertRaises(novel.LedgerMismatch):
            novel.approved_scene_texts(root)


class CompileCheckTests(ExampleMixin, MisenTestCase):
    def setUp(self) -> None:
        super().setUp()
        example = load_example()
        self.cards = example["scene_cards"]
        self.package = example["crack_package"]
        self.novel_text = example["novel_excerpt"]

    def check(self, package: dict | None = None, cards: dict | None = None, novel_text="default") -> dict:
        text = self.novel_text if novel_text == "default" else novel_text
        return crack.compile_check(cards or self.cards, text, package or self.package)

    def test_clean_package_passes_every_invariant(self) -> None:
        report = self.check()
        self.assertTrue(report["ok"], report["s1_issues"])
        ids = [g["id"] for g in report["gates"]]
        for prefix in ("I1_", "I2_", "I3_", "I4_", "I5_", "I6_", "I7_", "I8_"):
            self.assertTrue(any(i.startswith(prefix) for i in ids), prefix)
        self.assertEqual(report["metrics"]["compiled_scene_ids"], ["S01", "S02"])
        self.assertEqual(report["metrics"]["profile_id"], "crack_wrtn_ai")

    def seeded(self, mutate, expected: str, **kwargs) -> dict:
        package = copy.deepcopy(self.package)
        mutate(package)
        report = self.check(package, **kwargs)
        self.assertFalse(report["ok"])
        self.assertEqual(failed_gates(report), {expected}, report["s1_issues"])
        return report

    def test_i1_utf16_caps(self) -> None:
        self.seeded(lambda p: p.update(story_prompt=p["story_prompt"] + "가" * 5001), "I1_utf16_caps")

    def test_i1_counts_utf16_code_units_not_code_points(self) -> None:
        under = "가" * 4998 + "😀"
        self.assertEqual(crack.utf16_len(under), 5000)
        self.assertEqual(gate_row(self.check({**self.package, "story_prompt": under}), "I1_utf16_caps")["status"], "PASS")
        over = "가" * 4999 + "😀"
        self.assertEqual(len(over), 5000)
        report = self.check({**self.package, "story_prompt": over})
        self.assertEqual(gate_row(report, "I1_utf16_caps")["status"], "FAIL")

    def test_i1_each_field_has_its_own_cap(self) -> None:
        profile = crack.load_platform_profile()
        cases = {
            "summary": lambda p: p.update(summary="가" * (profile["summary_max_utf16"] + 1)),
            "creator_comment": lambda p: p.update(creator_comment="가" * (profile["creator_comment_max_utf16"] + 1)),
            "keywordbook_keyword": lambda p: p["keywordbook"][1].update(keywords=["가" * (profile["keywordbook_keyword_max_utf16"] + 1)]),
            "opening": lambda p: p["starting_sets"][0].update(opening="가" * (profile["starting_opening_max_utf16"] + 1)),
            "trigger": lambda p: p["image_triggers"][0].update(trigger="가" * (profile["image_trigger_vocab_max_utf16"] + 1)),
        }
        for name, mutate in cases.items():
            with self.subTest(field=name):
                package = copy.deepcopy(self.package)
                mutate(package)
                self.assertEqual(gate_row(self.check(package), "I1_utf16_caps")["status"], "FAIL")

    def test_i1b_slot_cap_is_informational(self) -> None:
        package = copy.deepcopy(self.package)
        base = package["image_slots"][0]
        package["image_slots"] = [{**base, "asset_id": f"slot{n}", "action": f"행동{n}"}
                                  for n in range(crack.load_platform_profile()["image_slots_default_cap"] + 1)]
        package["image_triggers"] = [{"trigger": f"분류_상황{n}", "asset_id": f"slot{n}"} for n in range(101)]
        row = gate_row(self.check(package), "I1b_image_slots_tier_cap")
        self.assertEqual((row["status"], row["tag"]), ("WARN", "INFO"))

    def test_i2_keywordbook_simultaneous_cap(self) -> None:
        def mutate(package: dict) -> None:
            package["keywordbook"] += [{"name": f"순찰{n}", "keywords": ["순찰"], "prompt": f"순찰 {n}"} for n in range(5)]
            package["test_utterances"] = ["순찰을 돈다"]
        self.seeded(mutate, "I2_keywordbook_simultaneous")

    def test_i3_trigger_bijection_and_expression_clones(self) -> None:
        self.seeded(lambda p: p["image_triggers"].append({"trigger": "등대_자정", "asset_id": "extra"}),
                    "I3_trigger_bijection_and_clones")

        def clone(package: dict) -> None:
            twin = {**package["image_slots"][0], "asset_id": "mujin_rope2", "emotion_archetype": "분노"}
            package["image_slots"].append(twin)
            package["image_triggers"].append({"trigger": "무진_매듭", "asset_id": "mujin_rope2"})
        report = self.seeded(clone, "I3_trigger_bijection_and_clones")
        self.assertIn("표정 클론", gate_row(report, "I3_trigger_bijection_and_clones")["message"])

    def test_i4_user_ghostwriting_in_openings(self) -> None:
        for line in ("\n당신은 고개를 끄덕이며 장부를 받아 들었다.", "\n**당신** | \"알겠습니다.\"", "\n당신은 속으로 이미 결심했다고 느꼈다."):
            with self.subTest(line=line):
                self.seeded(lambda p, line=line: p["starting_sets"][0].update(opening=p["starting_sets"][0]["opening"] + line),
                            "I4_no_user_ghostwriting")

    def test_i4_protagonist_name_counts_as_the_user_slot(self) -> None:
        self.seeded(lambda p: p["starting_sets"][0].update(
            opening=p["starting_sets"][0]["opening"] + "\n하람은 고개를 끄덕이며 장부를 받아 들었다."), "I4_no_user_ghostwriting")

    def test_i4_skips_rule_lines_in_prompts_and_npc_speech(self) -> None:
        report = self.check()
        self.assertEqual(gate_row(report, "I4_no_user_ghostwriting")["status"], "PASS")
        package = copy.deepcopy(self.package)
        package["story_prompt"] += "\n당신은 스스로 결정해야 하며 대신 쓰지 않는다.\n"
        self.assertEqual(gate_row(self.check(package), "I4_no_user_ghostwriting")["status"], "PASS")

    def test_i5_sequel_text_must_not_leak_into_the_chat_openings(self) -> None:
        self.seeded(lambda p: p["starting_sets"][0].update(opening=p["starting_sets"][0]["opening"] + SEQUEL_LEAK),
                    "I5_novel_sequel_leak")

    def test_i5_is_skipped_without_a_manuscript(self) -> None:
        package = copy.deepcopy(self.package)
        package["starting_sets"][0]["opening"] += SEQUEL_LEAK
        skipped = self.check(package, novel_text=None)
        self.assertEqual(gate_row(skipped, "I5_novel_sequel_leak")["status"], "SKIP_NO_MANUSCRIPT")
        self.assertTrue(skipped["ok"], skipped["s1_issues"])
        self.assertFalse(self.check(package)["ok"])

    def test_i5_warns_when_the_manuscript_has_no_markers(self) -> None:
        report = self.check(novel_text="<!-- scene: S01 -->\n마커 없는 원고.\n")
        self.assertEqual(gate_row(report, "I5_novel_sequel_leak")["status"], "WARN")

    def test_i6_every_disaster_and_dilemma_needs_a_lever_or_hook(self) -> None:
        self.seeded(lambda p: p["npc_levers"][0].update(source=["S09.disaster"]), "I6_disaster_dilemma_levers")

    def test_i7_ledger_tokens_must_reach_the_crack_text(self) -> None:
        package = replace_everywhere(self.package, "젖은 밧줄", "마른 줄")
        report = self.check(package)
        self.assertEqual(failed_gates(report), {"I7_ledger_tokens_in_crack"})
        self.assertIn("젖은 밧줄", gate_row(report, "I7_ledger_tokens_in_crack")["message"])

    def test_i8_the_protagonist_choice_must_not_be_scripted_in_an_opening(self) -> None:
        self.seeded(lambda p: p["starting_sets"][0].update(opening=p["starting_sets"][0]["opening"] + FORK_CHOICE_LEAK),
                    "I8_decision_fork_unscripted")

    def test_f1_thin_forks_warn_without_failing(self) -> None:
        cards = copy.deepcopy(self.cards)
        cards["scenes"][0]["decision_fork"]["options"] = ["배 이름을 적는다", "빈칸으로 둔다"]
        report = self.check(cards=cards)
        self.assertTrue(report["ok"])
        self.assertEqual(gate_row(report, "F1_fork_options")["status"], "WARN")
        self.assertFalse(crack.compile_check(cards, self.novel_text, self.package, strict=True)["ok"])

    def test_scene_window_limits_which_scenes_are_checked(self) -> None:
        package = copy.deepcopy(self.package)
        package["compiled_scene_ids"] = ["S01"]
        package["npc_levers"] = [lever for lever in package["npc_levers"] if "S01" in lever["source"][0]]
        package["starting_sets"][0]["hooks"] = [h for h in package["starting_sets"][0]["hooks"] if h["source"].startswith("S01")]
        self.assertTrue(self.check(package)["ok"])

    def test_cli_compile_check_with_and_without_the_novel(self) -> None:
        root, _ = self.stage_example()
        base = ("crack", "compile-check", "--cards", str(root / "scene_cards.json"), "--crack", str(root / "crack_package.json"))
        code, report = self.run_cli_json(*base, "--novel", str(root / "manuscript.md"))
        self.assertEqual(code, 0, report)
        self.assertEqual(gate_row(report, "I5_novel_sequel_leak")["status"], "PASS")
        code, report = self.run_cli_json(*base)
        self.assertEqual(code, 0, report)
        self.assertEqual(gate_row(report, "I5_novel_sequel_leak")["status"], "SKIP_NO_MANUSCRIPT")
        self.assertEqual(report["subcommand"], "compile-check")

    def test_cli_input_errors_exit_two_and_failures_exit_one(self) -> None:
        root, _ = self.stage_example()
        self.assertEqual(self.run_cli("crack", "compile-check", "--cards", str(root / "nope.json"),
                                      "--crack", str(root / "crack_package.json"))[0], 2)
        bad = copy.deepcopy(self.package)
        bad["story_prompt"] += "가" * 5001
        write_json(root / "bad.json", bad)
        self.assertEqual(self.run_cli("crack", "compile-check", "--cards", str(root / "scene_cards.json"),
                                      "--crack", str(root / "bad.json"))[0], 1)

    def test_platform_profile_override_is_validated(self) -> None:
        override = write_json(self.tmp / "profile.json", {"prompt_max_utf16": "many"})
        with self.assertRaises(ValueError):
            crack.load_platform_profile(override)
        tighter = write_json(self.tmp / "tight.json", {"prompt_max_utf16": 100})
        profile = crack.load_platform_profile(tighter)
        self.assertEqual(gate_row(crack.compile_check(self.cards, self.novel_text, self.package, profile),
                                  "I1_utf16_caps")["status"], "FAIL")


class WorkSpecTests(ExampleMixin, MisenTestCase):
    def export(self, root: Path, *extra: str, out: str = "work_spec.json") -> tuple[int, dict]:
        return self.run_cli_json("crack", "export-work-spec", "--cards", str(root / "scene_cards.json"),
                                 "--crack", str(root / "crack_package.json"), "--novel", str(root / "manuscript.md"),
                                 "--layout-dir", str(root / "stage"), "--out", str(root / out), *extra)

    def test_export_writes_a_clean_work_spec_that_matches_the_example(self) -> None:
        root, example = self.stage_example()
        code, report = self.export(root)
        self.assertEqual(code, 0, report)
        spec = json.loads((root / "work_spec.json").read_text(encoding="utf-8"))
        self.assertEqual(spec["schema_version"], "work_spec/1")
        self.assertEqual(spec, example["work_spec"])
        self.assertEqual(spec["provenance"]["generator"], "misen crack export-work-spec")
        gates = {g["id"] for g in report["gates"]}
        self.assertLessEqual({"export.cards_locked", "export.compile_check", "export.preflight_strict_prose"}, gates)

    def test_provenance_binds_the_two_inputs(self) -> None:
        root, example = self.stage_example()
        self.export(root)
        spec = json.loads((root / "work_spec.json").read_text(encoding="utf-8"))
        self.assertEqual(spec["provenance"]["scene_cards_sha256"], crack.canonical_sha256(example["scene_cards"]))
        self.assertEqual(spec["provenance"]["crack_package_sha256"], crack.canonical_sha256(example["crack_package"]))
        self.assertEqual(spec["provenance"]["compiled_scene_ids"], ["S01", "S02"])

    def test_preflight_validates_work_spec_v1(self) -> None:
        root, _ = self.stage_example()
        self.export(root, out="clean.json")
        code, report = self.run_cli_json("crack", "preflight", "--spec", str(root / "clean.json"), "--strict-prose")
        self.assertEqual(code, 0, report)
        self.assertTrue(report["ok"])
        self.assertEqual(report["metrics"]["target"], "남성향")
        self.assertEqual(report["metrics"]["asset_count"], 2)
        self.assertEqual(report["metrics"]["prose_humanize_report"]["label"], "spec_prose")

    def test_resolve_spec_blocks_traversal_anchors_and_escaping_symlinks(self) -> None:
        root, example = self.stage_example()
        (self.tmp / "secret.txt").write_text("기밀 원고\n", encoding="utf-8")
        for bad_rel in ("../secret.txt", str((self.tmp / "secret.txt").resolve()), "/etc/passwd", "C" + ":\\secret.txt"):
            with self.subTest(bad_rel=bad_rel):
                spec = copy.deepcopy(example["work_spec"])
                spec["custom_template_file"] = bad_rel
                with self.assertRaises(ValueError):
                    crack.resolve_spec(spec, root)
                spec_p = copy.deepcopy(example["work_spec"])
                spec_p["start_settings"][0]["prologue_file"] = bad_rel
                with self.assertRaises(ValueError):
                    crack.resolve_spec(spec_p, root)

        link_path = root / "escape.txt"
        try:
            os.symlink(self.tmp / "secret.txt", link_path)
            symlink_created = True
        except (OSError, NotImplementedError):
            symlink_created = False
        if symlink_created:
            spec = copy.deepcopy(example["work_spec"])
            spec["custom_template_file"] = "escape.txt"
            with self.assertRaisesRegex(ValueError, "symlink|escapes"):
                crack.resolve_spec(spec, root)

    def test_ending_simulation_worst_case_completes_under_50ms(self) -> None:
        stats = {
            "s1": {"id": "s1", "min": 0, "max": 100, "default": 50,
                   "delta_guide": {"a": [-2, 0, 2], "b": [1, -1, 3]}},
            "s2": {"id": "s2", "min": 0, "max": 100, "default": 50,
                   "delta_guide": {"a": [2, 0, -2], "b": [-1, 1, -3]}},
            "s3": {"id": "s3", "min": 0, "max": 100, "default": 10,
                   "delta_guide": {"a": [-1, 2, 1], "b": [0, -2, 3]}},
            "s4": {"id": "s4", "min": 0, "max": 100, "default": 20,
                   "delta_guide": {"a": [1, -1, 2], "b": [-2, 1, 0]}},
            "s5": {"id": "s5", "min": 0, "max": 100, "default": 0,
                   "delta_guide": {"a": [1, 2, 3], "b": [-1, 0, 2]}},
            "s6": {"id": "s6", "min": 0, "max": 100, "default": 30,
                   "delta_guide": {"a": [-3, 1, 2], "b": [2, -1, 1]}},
        }
        endings = {
            "e_reach": {"id": "e_reach", "rarity": "N", "min_turn": 10, "logic": "AND",
                        "conditions": [{"stat_id": "s5", "op": ">=", "value": 10}],
                        "trigger_prompt": "reach", "epilogue": "ok"},
            "e_unreach": {"id": "e_unreach", "rarity": "SSR", "min_turn": 10, "logic": "AND",
                          "conditions": [
                              {"stat_id": "s1", "op": ">=", "value": 80},
                              {"stat_id": "s2", "op": ">=", "value": 80},
                          ],
                          "trigger_prompt": "unreach", "epilogue": "no"},
        }
        stat_ids = ["s1", "s2", "s3", "s4", "s5", "s6"]
        starts = [
            {"id": f"st{i}", "stat_ids": stat_ids, "ending_ids": ["e_reach", "e_unreach"]}
            for i in range(3)
        ]
        errors: list[str] = []
        warnings: list[str] = []
        t0 = time.perf_counter()
        res = crack._ending_simulation(starts, stats, endings, 1000, errors, warnings)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 50.0, f"_ending_simulation took {elapsed_ms:.2f}ms")
        self.assertEqual(errors, [])
        self.assertIsNone(res["st0"]["endings"]["e_unreach"]["p50"])
        self.assertEqual(res["st0"]["endings"]["e_unreach"]["reach_rate"], 0.0)

    def test_unknown_schema_is_an_input_error(self) -> None:
        root, example = self.stage_example()
        spec = {**example["work_spec"], "schema_version": "4.0"}
        write_json(root / "old.json", spec)
        code, out, _err = self.run_cli("crack", "preflight", "--spec", str(root / "old.json"))
        self.assertEqual(code, 2)
        self.assertIn("work_spec/1", out)

    def test_failed_validation_blocks_the_export(self) -> None:
        root, example = self.stage_example()
        package = copy.deepcopy(example["crack_package"])
        package["starting_sets"][0]["opening"] += "\n당신은 고개를 끄덕이며 장부를 받아 들었다."
        write_json(root / "crack_package.json", package)
        code, report = self.export(root)
        self.assertEqual(code, 1)
        self.assertFalse((root / "work_spec.json").exists())
        self.assertEqual(gate_row(report, "export.compile_check")["status"], "FAIL")
        self.assertIn("blocked", report["metrics"])

    def test_broken_stage_layout_blocks_the_export(self) -> None:
        root, example = self.stage_example()
        layout = example["stage"]["loc01_lamp_room"]
        layout["objects"] = []
        write_json(root / "stage" / "loc01_lamp_room" / "layout.json", layout)
        code, report = self.export(root)
        self.assertEqual(code, 1)
        self.assertEqual(gate_row(report, "export.cards_locked")["status"], "FAIL")

    def test_report_file_and_missing_front_door_fields(self) -> None:
        root, example = self.stage_example()
        package = copy.deepcopy(example["crack_package"])
        package["front_door"]["one_line_intro"] = ""
        write_json(root / "crack_package.json", package)
        code, report = self.export(root, "--report", str(root / "report.json"))
        self.assertEqual(code, 0)
        self.assertTrue((root / "report.json").is_file())
        self.assertEqual(gate_row(report, "export.front_door_fields")["status"], "WARN")

    def test_preflight_enforces_template_headroom_and_utf16_caps(self) -> None:
        root, example = self.stage_example()
        _, hard_cap, _ = crack.template_limits(crack.load_platform_profile())
        self.assertEqual(hard_cap, 4250)
        spec = copy.deepcopy(example["work_spec"])
        spec["custom_template"] = spec["custom_template"] + "가" * hard_cap
        write_json(root / "long.json", spec)
        code, report = self.run_cli_json("crack", "preflight", "--spec", str(root / "long.json"))
        self.assertEqual(code, 1)
        self.assertTrue(any("4,250" in e for e in report["errors"]), report["errors"])
        spec = copy.deepcopy(example["work_spec"])
        spec["front_door"]["one_line_intro"] = "😀" * 16
        write_json(root / "intro.json", spec)
        code, report = self.run_cli_json("crack", "preflight", "--spec", str(root / "intro.json"))
        self.assertEqual(code, 1)
        self.assertTrue(any("UTF-16" in e for e in report["errors"]), report["errors"])

    def test_strict_prose_promotes_slop_to_an_error(self) -> None:
        root, example = self.stage_example()
        spec = copy.deepcopy(example["work_spec"])
        spec["front_door"]["detailed_description"] += "\n" + SLOP_TELLS
        write_json(root / "slop.json", spec)
        relaxed = self.run_cli("crack", "preflight", "--spec", str(root / "slop.json"))[0]
        strict = self.run_cli("crack", "preflight", "--spec", str(root / "slop.json"), "--strict-prose")[0]
        self.assertEqual(relaxed, 0)
        self.assertEqual(strict, 1)

    def test_media_plan_is_checked_against_asset_files_and_the_registered_list(self) -> None:
        root, example = self.stage_example()
        spec_path = write_json(root / "spec.json", example["work_spec"])
        assets = root / "assets"
        assets.mkdir()
        (assets / "mujin_rope.webp").write_bytes(WEBP_BYTES)
        code, report = self.run_cli_json("crack", "preflight", "--spec", str(spec_path), "--assets-dir", str(assets))
        self.assertEqual(code, 1)
        self.assertTrue(any("lamp_room_midnight" in e for e in report["errors"]))
        (assets / "lamp_room_midnight.webp").write_bytes(WEBP_BYTES)
        self.assertEqual(self.run_cli("crack", "preflight", "--spec", str(spec_path), "--assets-dir", str(assets))[0], 0)
        registered = root / "registered.txt"
        registered.write_text("mujin_rope\nlamp_room_midnight\nstray\n", encoding="utf-8")
        code, report = self.run_cli_json("crack", "preflight", "--spec", str(spec_path), "--registered", str(registered))
        self.assertEqual(code, 1)
        self.assertTrue(any("stray" in e for e in report["errors"]))

    def test_preflight_compile_writes_the_builder_package(self) -> None:
        root, example = self.stage_example()
        spec_path = write_json(root / "spec.json", example["work_spec"])
        out = root / "compiled"
        self.assertEqual(self.run_cli("crack", "preflight", "--spec", str(spec_path), "--compile", str(out))[0], 0)
        names = {p.name for p in out.iterdir()}
        self.assertLessEqual({"custom_prompt.txt", "matrix_plan.json", "endings.json", "keywordbooks.json"}, names)
        plan = json.loads((out / "matrix_plan.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["schema_version"], "matrix_plan/1")
        self.assertEqual(len(plan["spec_hash"]), 64)
        self.assertEqual({a["asset_id"] for a in plan["assets"]}, {"mujin_rope", "lamp_room_midnight"})

    def test_twin_overlay_validates_both_safety_variants(self) -> None:
        root, example = self.stage_example()
        spec = copy.deepcopy(example["work_spec"])
        spec["twin_overlay"] = {"safe": {}, "unsafe": {"front_door": {"one_line_intro": "폭풍 전야, 한 줄이 비었다"}}}
        path = write_json(root / "twin.json", spec)
        code, report = self.run_cli_json("crack", "preflight", "--spec", str(path))
        self.assertEqual(code, 0, report)
        self.assertEqual(set(report["variants"]), {"safe", "unsafe"})

    def test_init_spec_creates_a_skeleton_and_refuses_to_overwrite(self) -> None:
        target = self.tmp / "new" / "spec.json"
        self.assertEqual(self.run_cli("crack", "init-spec", str(target))[0], 0)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["schema_version"], "work_spec/1")
        self.assertEqual(self.run_cli("crack", "init-spec", str(target))[0], 2)
        self.assertEqual(self.run_cli("crack", "preflight", "--spec", str(target))[0], 1)

    def test_lint_prose_cli(self) -> None:
        clean = self.tmp / "clean.md"
        clean.write_text(LITERARY_PASSAGES["g3.md"], encoding="utf-8")
        self.assertEqual(self.run_cli("crack", "lint-prose", str(clean), "--strict-prose")[0], 0)
        sloppy = self.tmp / "sloppy.md"
        sloppy.write_text(SLOP_TELLS, encoding="utf-8")
        self.assertEqual(self.run_cli("crack", "lint-prose", str(sloppy), "--strict-prose")[0], 1)
        self.assertEqual(self.run_cli("crack", "lint-prose", str(self.tmp / "none.md"))[0], 2)


def matrix_slot(index: int, block: str, **extra) -> dict:
    base = {"asset_id": f"s{index:02d}", "block": block, "character": "무진", "action": f"행동{index}", "camera": "허리샷"}
    if block == "A":
        base.update(outfit="방수 외투", emotion_archetype=f"감정{index}")
    elif block == "B":
        base.update(narrative_turn=True)
    else:
        base.update(kind="stage_banner", cast_count=0, location_id=f"loc{index}")
        base.pop("character"), base.pop("camera"), base.pop("action")
    return {**base, **extra}


def matrix_batch(a: int, b: int, c: int) -> list[dict]:
    blocks = ["A"] * a + ["B"] * b + ["C"] * c
    return [matrix_slot(i, block) for i, block in enumerate(blocks)]


class VisualMatrixTests(MisenTestCase):
    def test_dense_mix_inside_the_tolerance_passes(self) -> None:
        report = crack.audit_visual_matrix_3block(matrix_batch(13, 4, 3))
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["metrics"]["ratios"]["A_state_change_dense"], 0.65)

    def test_tolerance_edge_is_inclusive_at_ten_points(self) -> None:
        inside = crack.audit_visual_matrix_3block(matrix_batch(15, 3, 2))
        self.assertTrue(inside["ok"], inside["errors"])
        self.assertAlmostEqual(inside["metrics"]["ratio_drift"]["A_state_change_dense"], 0.10)
        outside = crack.audit_visual_matrix_3block(matrix_batch(16, 2, 2))
        self.assertFalse(outside["ok"])
        self.assertTrue(any("3블록 비율 이탈" in e for e in outside["errors"]))

    def test_small_batches_only_warn_about_ratio_drift(self) -> None:
        report = crack.audit_visual_matrix_3block(matrix_batch(8, 0, 0))
        self.assertTrue(report["ok"], report["errors"])
        self.assertTrue(report["warnings"])

    def test_policy_can_change_the_tolerance(self) -> None:
        loose = crack.audit_visual_matrix_3block(matrix_batch(16, 2, 2), {"block_ratio_tolerance": 0.2})
        self.assertTrue(loose["ok"], loose["errors"])
        tight = crack.audit_visual_matrix_3block(matrix_batch(14, 3, 3), {"block_ratio_tolerance": 0.01})
        self.assertFalse(tight["ok"])

    def test_expression_clones_are_forbidden(self) -> None:
        slots = matrix_batch(13, 4, 3)
        slots[1] = {**slots[0], "asset_id": "twin", "emotion_archetype": "분노"}
        report = crack.audit_visual_matrix_3block(slots)
        self.assertFalse(report["ok"])
        self.assertEqual(report["metrics"]["expression_clone_count"], 1)
        self.assertEqual(report["metrics"]["expression_clones"][0]["asset_ids"], ["s00", "twin"])

    def test_block_rules(self) -> None:
        slots = matrix_batch(13, 4, 3)
        slots[0].pop("outfit")
        slots[14] = {**slots[14], "narrative_turn": False}
        slots[19] = {**slots[19], "kind": "card"}
        errors = "\n".join(crack.audit_visual_matrix_3block(slots)["errors"])
        self.assertIn("Block A", errors)
        self.assertIn("Block B", errors)
        self.assertIn("Block C", errors)
        self.assertIn("block은 A/B/C", "\n".join(crack.audit_visual_matrix_3block([{"asset_id": "x"}])["errors"]))

    def test_expansion_waits_for_the_first_batch_gate(self) -> None:
        slots = matrix_batch(13, 4, 3)
        for slot in slots:
            slot["batch"] = 1
        later = [{**matrix_slot(100 + n, "A"), "batch": 2} for n in range(2)]
        blocked = crack.audit_visual_matrix_3block(slots + later)
        self.assertTrue(any("게이트" in e for e in blocked["errors"]))
        approved = crack.audit_visual_matrix_3block(slots + later, first_batch_report={"cuts": 20, "passed": 14, "approved": True})
        self.assertFalse(any("게이트" in e for e in approved["errors"]))
        weak = crack.audit_visual_matrix_3block(slots + later, first_batch_report={"cuts": 20, "passed": 4, "approved": True})
        self.assertTrue(any("게이트" in e for e in weak["errors"]))

    def test_first_batch_canary_cap(self) -> None:
        slots = [{**s, "batch": 1} for s in matrix_batch(19, 4, 3)]
        self.assertTrue(any("카나리" in e for e in crack.audit_visual_matrix_3block(slots)["errors"]))

    def test_cli_reads_slots_or_assets_and_the_manifest_policy(self) -> None:
        plan = write_json(self.tmp / "plan.json", {"assets": matrix_batch(16, 2, 2)})
        self.assertEqual(self.run_cli("crack", "visual-matrix", str(plan))[0], 1)
        manifest = write_json(self.tmp / "manifest.json", {"visual_matrix_policy": {"block_ratio_tolerance": 0.2}})
        self.assertEqual(self.run_cli("crack", "visual-matrix", str(plan), "--manifest", str(manifest))[0], 0)
        slots = write_json(self.tmp / "slots.json", {"slots": matrix_batch(13, 4, 3)})
        self.assertEqual(self.run_cli("crack", "visual-matrix", str(slots))[0], 0)
        self.assertEqual(self.run_cli("crack", "visual-matrix", str(self.tmp / "missing.json"))[0], 2)

    def test_compiled_work_spec_preserves_block_c_slot_kinds(self) -> None:
        slots = matrix_batch(13, 4, 3)
        slots[-1] = {**slots[-1], "kind": "prop_insert"}
        spec = crack.build_work_spec({"scenes": []}, {
            "image_slots": slots,
            "image_triggers": [{"trigger": f"카테고리{i}_상황{i}", "asset_id": s["asset_id"]} for i, s in enumerate(slots)],
        })
        report = crack.audit_visual_matrix_3block(spec["media_matrix"]["cuts"])
        self.assertTrue(report["ok"], report["errors"])
        plain_cut = matrix_batch(13, 4, 3)
        plain_cut[-1] = {**plain_cut[-1], "kind": "cut"}
        self.assertFalse(crack.audit_visual_matrix_3block(plain_cut)["ok"])
        card_c = matrix_batch(13, 4, 3)
        card_c[-1] = {**card_c[-1], "kind": "card"}
        self.assertFalse(crack.audit_visual_matrix_3block(card_c)["ok"])


class TriggerProbeTests(MisenTestCase):
    def test_a_complete_grid_gives_four_probes(self) -> None:
        probes = crack.generate_2x2_trigger_probes({"categories": ["무진", "세영"], "situations": ["밧줄", "명단"]})
        self.assertEqual(len(probes), 4)
        for probe in probes:
            self.assertNotIn(probe["expect_asset_id"], probe["must_not_fire"])
            self.assertEqual(len(probe["must_not_fire"]), 3)
            self.assertIn(probe["category"], probe["utterance"])

    def test_probes_from_trigger_lists_and_cuts(self) -> None:
        triggers = [{"trigger": f"{c}_{s}", "asset_id": f"{c}{s}"} for c in ("무진", "세영") for s in ("밧줄", "명단")]
        self.assertEqual(len(crack.generate_2x2_trigger_probes(triggers)), 4)
        cuts = [{"category": c, "situation": s, "asset_id": f"{c}{s}"} for c in ("무진", "세영") for s in ("밧줄", "명단")]
        self.assertEqual(len(crack.generate_2x2_trigger_probes({"media_matrix": {"cuts": cuts}})), 4)

    def test_an_incomplete_grid_raises_for_the_strict_generator(self) -> None:
        with self.assertRaises(ValueError):
            crack.generate_2x2_trigger_probes([{"trigger": "무진_밧줄", "asset_id": "a"}, {"trigger": "세영_명단", "asset_id": "b"}])

    def test_the_report_falls_back_to_per_trigger_prose_and_dialogue_probes(self) -> None:
        triggers = [{"trigger": "무진_밧줄", "asset_id": "a"}, {"trigger": "세영_명단", "asset_id": "b"},
                    {"trigger": "등대_자정", "asset_id": "c"}]
        report = crack.trigger_probe_report(triggers)
        self.assertEqual(report["mode"], "per_trigger_prose_dialogue")
        self.assertEqual(len(report["probes"]), 6)
        self.assertEqual({p["form"] for p in report["probes"]}, {"prose", "dialogue"})
        self.assertTrue(report["warnings"])
        grid = crack.trigger_probe_report({"categories": ["무진", "세영"], "situations": ["밧줄", "명단"]})
        self.assertEqual(grid["mode"], "2x2_grid")
        self.assertEqual(grid["warnings"], [])

    def test_overlapping_vocabulary_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            crack.trigger_probe_report({"categories": ["무진", "무진님"], "situations": ["밧줄", "명단"]})

    def test_cli(self) -> None:
        grid = write_json(self.tmp / "grid.json", {"categories": ["무진", "세영"], "situations": ["밧줄", "명단"]})
        code, report = self.run_cli_json("crack", "trigger-probes", str(grid))
        self.assertEqual((code, report["mode"]), (0, "2x2_grid"))
        partial = write_json(self.tmp / "partial.json", [{"trigger": "무진_밧줄", "asset_id": "a"}])
        self.assertEqual(self.run_cli("crack", "trigger-probes", str(partial))[0], 0)
        self.assertEqual(self.run_cli("crack", "trigger-probes", str(partial), "--strict")[0], 1)
        empty = write_json(self.tmp / "empty.json", [])
        self.assertEqual(self.run_cli("crack", "trigger-probes", str(empty))[0], 2)


class GateAReviewTests(MisenTestCase):
    def receipt(self, rows: list[dict]) -> Path:
        return write_json(self.tmp / "reroll_queue.json", {"queue": rows})

    def pending(self, asset_id: str, **extra) -> dict:
        return {"asset_id": asset_id, "ok": True, "image_sha256": "a" * 64, "age_review": "pending", **extra}

    def test_pending_rows_become_ok_with_a_timestamp(self) -> None:
        path = self.receipt([self.pending("a1"), self.pending("a2")])
        code, report = self.run_cli_json("crack", "approve-gate-a", "--receipt", str(path), "--age-review", "ok")
        self.assertEqual(code, 0, report)
        self.assertEqual(report["approved"], ["a1", "a2"])
        saved = json.loads(path.read_text(encoding="utf-8"))
        for row in saved["queue"]:
            self.assertEqual(row["age_review"], "ok")
            self.assertRegex(row["age_review_utc"], r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}[+]00:00$")
            self.assertEqual(row["image_sha256"], "a" * 64)

    def test_only_the_named_assets_are_approved(self) -> None:
        path = self.receipt([self.pending("a1"), self.pending("a2")])
        report = crack.approve_gate_a(path, "ok", ["a2"])
        self.assertEqual(report["approved"], ["a2"])
        states = {r["asset_id"]: r["age_review"] for r in json.loads(path.read_text(encoding="utf-8"))["queue"]}
        self.assertEqual(states, {"a1": "pending", "a2": "ok"})

    def test_failed_qa_or_missing_hash_is_never_approved(self) -> None:
        path = self.receipt([self.pending("bad", ok=False), self.pending("nohash", image_sha256=""), self.pending("good")])
        code, report = self.run_cli_json("crack", "approve-gate-a", "--receipt", str(path), "--age-review", "ok")
        self.assertEqual(code, 1)
        self.assertEqual(report["approved"], ["good"])
        self.assertEqual({s["asset_id"] for s in report["skipped"]}, {"bad", "nohash"})
        states = {r["asset_id"]: r["age_review"] for r in json.loads(path.read_text(encoding="utf-8"))["queue"]}
        self.assertEqual((states["bad"], states["nohash"]), ("pending", "pending"))

    def test_repeating_the_approval_changes_nothing(self) -> None:
        path = self.receipt([self.pending("a1")])
        crack.approve_gate_a(path, "ok")
        first = path.read_text(encoding="utf-8")
        report = crack.approve_gate_a(path, "ok")
        self.assertEqual((report["approved"], report["already_approved"]), ([], ["a1"]))
        self.assertEqual(path.read_text(encoding="utf-8"), first)

    def test_unknown_asset_and_malformed_receipt_are_input_errors(self) -> None:
        path = self.receipt([self.pending("a1")])
        self.assertEqual(self.run_cli("crack", "approve-gate-a", "--receipt", str(path), "--age-review", "ok",
                                      "--asset-id", "ghost")[0], 2)
        bad = write_json(self.tmp / "bad.json", {"rows": []})
        self.assertEqual(self.run_cli("crack", "approve-gate-a", "--receipt", str(bad), "--age-review", "ok")[0], 2)
        self.assertEqual(self.run_cli("crack", "approve-gate-a", "--receipt", str(path), "--age-review", "pending")[0], 2)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["queue"][0]["age_review"], "pending")
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.endswith(".tmp")], [])


class ShowcaseAndAuditTests(ExampleMixin, MisenTestCase):
    def spec(self, **overrides) -> dict:
        spec = load_example()["work_spec"]
        spec["showcase"] = {"enabled": True, "cover": "cover.webp"}
        spec.update(overrides)
        return spec

    def test_showcase_page_and_banner_are_written_locally(self) -> None:
        path = write_json(self.tmp / "spec.json", self.spec())
        out = self.tmp / "show"
        code, report = self.run_cli_json("crack", "showcase", "--spec", str(path),
                                         "--asset-base-url", "https://assets.example.test/lamp", "--out", str(out))
        self.assertEqual(code, 0, report)
        page = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("https://assets.example.test/lamp/cover.webp", page)
        self.assertIn("등대 일지의 빈칸", page)
        self.assertIn("default-src 'none'", page)
        self.assertTrue((out / "crack_description_banner.md").read_text(encoding="utf-8").startswith("!["))

    def test_showcase_refuses_unsafe_inputs(self) -> None:
        good = write_json(self.tmp / "good.json", self.spec())
        out = str(self.tmp / "show")
        self.assertEqual(self.run_cli("crack", "showcase", "--spec", str(good), "--asset-base-url",
                                      "http://assets.example.test/x", "--out", out)[0], 2)
        track_b = write_json(self.tmp / "b.json", self.spec(track=crack.TRACK_B))
        self.assertEqual(self.run_cli("crack", "showcase", "--spec", str(track_b), "--asset-base-url",
                                      "https://assets.example.test/x", "--out", out)[0], 1)
        unsafe = write_json(self.tmp / "u.json", self.spec(safety_rating="unsafe"))
        self.assertEqual(self.run_cli("crack", "showcase", "--spec", str(unsafe), "--asset-base-url",
                                      "https://assets.example.test/x", "--out", out)[0], 1)
        leaky = self.spec()
        leaky["front_door"]["detailed_description"] += "\nsecret: abcd1234efgh"
        path = write_json(self.tmp / "leaky.json", leaky)
        self.assertEqual(self.run_cli("crack", "showcase", "--spec", str(path), "--asset-base-url",
                                      "https://assets.example.test/x", "--out", out)[0], 1)
        self.assertFalse(Path(out).exists())

    def test_track_b_spec_cannot_enable_a_showcase_in_preflight(self) -> None:
        path = write_json(self.tmp / "b.json", self.spec(track=crack.TRACK_B))
        code, report = self.run_cli_json("crack", "preflight", "--spec", str(path))
        self.assertEqual(code, 1)
        self.assertTrue(any("오리지널 투고" in e for e in report["errors"]))

    def test_release_audit_blocks_public_exposure_of_an_unreleased_original(self) -> None:
        clean = write_json(self.tmp / "m1.json", {"release_track": crack.TRACK_A, "assets": []})
        self.assertEqual(self.run_cli("crack", "release-audit", str(clean))[0], 0)
        exposed = write_json(self.tmp / "m2.json", {"release_track": crack.TRACK_B, "showcase": {"enabled": True}, "assets": []})
        code, report = self.run_cli_json("crack", "release-audit", str(exposed))
        self.assertEqual(code, 1)
        self.assertTrue(any("showcase.enabled" in e for e in report["errors"]))
        shared = write_json(self.tmp / "m3.json", {"release_track": crack.TRACK_A, "nlm_vault": {"allow_public_share": True}})
        self.assertEqual(self.run_cli("crack", "release-audit", str(shared))[0], 1)
        unknown = write_json(self.tmp / "m4.json", {"release_track": "nowhere"})
        self.assertEqual(self.run_cli("crack", "release-audit", str(unknown))[0], 1)

    def test_release_audit_applies_the_work_level_model_ban(self) -> None:
        manifest = {"release_track": crack.TRACK_A, "rights_policy": {"banned_models": ["Synthetic-Model-X"]},
                    "assets": [{"id": "cover", "provenance": "rendered with synthetic model x v2"}]}
        code, report = self.run_cli_json("crack", "release-audit", str(write_json(self.tmp / "m.json", manifest)))
        self.assertEqual(code, 1)
        self.assertTrue(any("Synthetic-Model-X" in e for e in report["errors"]))


class NotionArchiveTests(MisenTestCase):
    PAGES = [
        {"id": SYNTHETIC_PAGE_IDS[0], "title": "세계관 정본"},
        {"id": SYNTHETIC_PAGE_IDS[0].replace("-", "").upper(), "title": "같은 페이지, 다른 표기"},
        {"id": "00000000-0000-4000-8000-000000000004", "title": "Lorebook 초안", "parent_id": None},
        {"id": "00000000-0000-4000-8000-000000000005", "title": "자식", "parent_id": SYNTHETIC_PAGE_IDS[0]},
        {"id": "00000000-0000-4000-8000-000000000006", "title": "검수 메모 3차"},
    ]

    def write_pages(self) -> Path:
        return write_json(self.tmp / "pages.json", {"pages": self.PAGES})

    def test_protected_ids_children_and_titles_are_kept(self) -> None:
        self.use_rig_fixture()
        code, report = self.run_cli_json("crack", "notion-archive-plan", "--pages", str(self.write_pages()))
        self.assertEqual(code, 0, report)
        self.assertEqual([p["id"] for p in report["archive"]], ["00000000-0000-4000-8000-000000000006"])
        reasons = {p["id"]: p["reason"] for p in report["protected"]}
        self.assertEqual(reasons[SYNTHETIC_PAGE_IDS[0]], "protected_lorebook_page_id")
        self.assertEqual(reasons[self.PAGES[1]["id"]], "protected_lorebook_page_id")
        self.assertEqual(reasons["00000000-0000-4000-8000-000000000004"], "protected_title")
        self.assertEqual(reasons["00000000-0000-4000-8000-000000000005"], "protected_lorebook_child")

    def test_manifest_lists_only_add_protection(self) -> None:
        self.use_rig_fixture()
        manifest = write_json(self.tmp / "manifest.json", {"protected_titles": ["검수 메모"],
                                                           "protected_lorebook_page_ids": ["00000000-0000-4000-8000-000000000006"]})
        code, report = self.run_cli_json("crack", "notion-archive-plan", "--pages", str(self.write_pages()),
                                         "--manifest", str(manifest))
        self.assertEqual(code, 0)
        self.assertEqual(report["archive"], [])

    def test_missing_protection_list_fails_closed(self) -> None:
        pages = self.write_pages()
        code, report = self.run_cli_json("crack", "notion-archive-plan", "--pages", str(pages))
        self.assertEqual(code, 2)
        self.assertEqual(report["archive"], [])
        self.assertIn("notion", report["error"].lower())
        with self.assertRaises(rigmod.NotionProtectionMissing):
            crack.notion_archive_plan(self.PAGES)

    def test_an_empty_protected_id_list_fails_closed(self) -> None:
        home = self.use_rig_fixture()
        write_json(home / "integrations" / "notion.json", {"protected_lorebook_page_ids": [], "protected_titles": ["Lorebook"]})
        code, report = self.run_cli_json("crack", "notion-archive-plan", "--pages", str(self.write_pages()))
        self.assertEqual(code, 2)
        self.assertEqual(report["archive"], [])

    def test_pages_without_an_id_are_input_errors(self) -> None:
        self.use_rig_fixture()
        bad = write_json(self.tmp / "bad.json", [{"title": "no id"}])
        self.assertEqual(self.run_cli("crack", "notion-archive-plan", "--pages", str(bad))[0], 2)


class ReleaseBuildTests(ExampleMixin, MisenTestCase):
    def objects(self, root: Path, example: dict, visual: dict[str, bytes] | None = None, prose: dict | None = None) -> list[dict]:
        entries = []
        folder = root / "objects"
        folder.mkdir(exist_ok=True)
        for sid, body in (scene_bodies(example) if prose is None else prose).items():
            path = folder / f"{sid}.md"
            path.write_bytes(body.encode("utf-8"))
            entries.append({"beat_id": sid, "kind": "prose", "object_path": str(path),
                            "sha256": rigmod.sha256_bytes(body.encode("utf-8"))})
        for aid, data in (visual or {}).items():
            path = folder / f"{aid}.bin"
            path.write_bytes(data)
            entries.append({"beat_id": aid, "kind": "visual", "object_path": str(path), "sha256": rigmod.sha256_bytes(data)})
        return entries

    def test_release_package_comes_from_ledger_objects_only(self) -> None:
        root, example = self.stage_example()
        visual = {"mujin_rope": WEBP_BYTES, "lamp_room_midnight": PNG_BYTES, "unplanned_extra": PNG_BYTES}
        out = root / "release" / "crack"
        result = crack.build_release(self.objects(root, example, visual), root, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(json.loads((out / "work_spec.json").read_text(encoding="utf-8")), example["work_spec"])
        self.assertEqual(result["work_spec_sha256"], rigmod.sha256_file(out / "work_spec.json"))
        self.assertEqual((out / "media" / "mujin_rope.webp").read_bytes(), WEBP_BYTES)
        self.assertEqual((out / "media" / "lamp_room_midnight.png").read_bytes(), PNG_BYTES)
        self.assertFalse((out / "media" / "unplanned_extra.png").exists())
        self.assertTrue(any("unplanned_extra" in w for w in result["warnings"]))
        self.assertEqual([s["id"] for s in result["scenes"]], ["S01", "S02"])
        self.assertTrue(result["manuscript_checked"])
        self.assertTrue((out / "compiled" / "custom_prompt.txt").is_file())
        self.assertTrue((out / "reports" / "compile_check.json").is_file())

    def test_missing_images_are_reported_not_invented(self) -> None:
        root, example = self.stage_example()
        out = root / "release" / "crack"
        result = crack.build_release(self.objects(root, example, {"mujin_rope": WEBP_BYTES}), root, out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["missing_media"], ["lamp_room_midnight"])
        self.assertEqual([m["asset_id"] for m in result["media"]], ["mujin_rope"])

    def test_without_prose_objects_i5_is_skipped(self) -> None:
        root, example = self.stage_example()
        result = crack.build_release(self.objects(root, example, prose={}), root, root / "release" / "crack")
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["manuscript_checked"])
        report = json.loads((root / "release" / "crack" / "reports" / "compile_check.json").read_text(encoding="utf-8"))
        self.assertEqual(gate_row(report, "I5_novel_sequel_leak")["status"], "SKIP_NO_MANUSCRIPT")

    def test_a_tampered_object_stops_the_build_before_anything_is_written(self) -> None:
        root, example = self.stage_example()
        entries = self.objects(root, example)
        Path(entries[0]["object_path"]).write_bytes(b"tampered")
        out = root / "release" / "crack"
        result = crack.build_release(entries, root, out)
        self.assertFalse(result["ok"])
        self.assertIn("해시", result["errors"][0])
        self.assertFalse(out.exists())

    def test_a_failing_invariant_blocks_the_package(self) -> None:
        root, example = self.stage_example()
        package = copy.deepcopy(example["crack_package"])
        package["starting_sets"][0]["opening"] += FORK_CHOICE_LEAK
        write_json(root / "crack_package.json", package)
        out = root / "release" / "crack"
        result = crack.build_release(self.objects(root, example), root, out)
        self.assertFalse(result["ok"])
        self.assertFalse((out / "work_spec.json").exists())

    def test_sequel_leak_is_found_from_the_approved_prose(self) -> None:
        root, example = self.stage_example()
        package = copy.deepcopy(example["crack_package"])
        package["starting_sets"][0]["opening"] += SEQUEL_LEAK
        write_json(root / "crack_package.json", package)
        result = crack.build_release(self.objects(root, example), root, root / "release" / "crack")
        self.assertFalse(result["ok"])

    def test_missing_design_files_and_unknown_images_are_refused(self) -> None:
        root, example = self.stage_example()
        (root / "crack_package.json").unlink()
        result = crack.build_release([], root, root / "release" / "crack")
        self.assertFalse(result["ok"])
        self.assertIn("crack_package.json", result["errors"][0])
        root2, example2 = self.stage_example("second")
        result = crack.build_release(self.objects(root2, example2, {"mujin_rope": b"not an image"}), root2, root2 / "release" / "crack")
        self.assertFalse(result["ok"])
        self.assertFalse((root2 / "release" / "crack" / "work_spec.json").exists())


class ExampleAndSchemaTests(ExampleMixin, MisenTestCase):
    def test_example_scene_cards_match_the_packaged_schema(self) -> None:
        schema = rigmod.load_schema("scene_cards")
        self.assertEqual(rigmod.validate_schema(load_example()["scene_cards"], schema), [])

    def test_schema_rejects_structural_mistakes(self) -> None:
        schema = rigmod.load_schema("scene_cards")
        cards = load_example()["scene_cards"]
        cards["scenes"][0]["disaster"] = "maybe"
        cards["scenes"][1]["causal_link_from_prev"] = "and_then"
        cards["genre_profile"] = "western"
        cards["corners"][0]["attack_vector"] = "bribe"
        errors = "\n".join(rigmod.validate_schema(cards, schema))
        for needle in ("disaster", "causal_link_from_prev", "genre_profile", "attack_vector"):
            self.assertIn(needle, errors)
        self.assertTrue(rigmod.validate_schema({"scenes": []}, schema))
        self.assertTrue(rigmod.validate_schema({}, schema))

    def test_example_is_synthetic_and_self_consistent(self) -> None:
        example = load_example()
        text = json.dumps(example, ensure_ascii=False)
        for forbidden in ("D:\\", "C:\\", "notion.so", "@"):
            self.assertNotIn(forbidden, text)
        self.assertEqual(example["work_spec"]["schema_version"], "work_spec/1")
        self.assertEqual(len(example["scene_cards"]["scenes"]), 2)

    def test_example_runs_the_documented_commands(self) -> None:
        root, example = self.stage_example()
        code, report = self.run_cli_json("prose", "cards", str(root / "scene_cards.json"), "--layout-dir", str(root / "stage"))
        self.assertEqual(code, 0, report)
        base = ("--cards", str(root / "scene_cards.json"), "--crack", str(root / "crack_package.json"))
        self.assertEqual(self.run_cli("crack", "compile-check", *base, "--novel", str(root / "manuscript.md"))[0], 0)
        self.assertEqual(self.run_cli("crack", "export-work-spec", *base, "--novel", str(root / "manuscript.md"),
                                      "--layout-dir", str(root / "stage"), "--out", str(root / "work_spec.json"))[0], 0)
        self.assertEqual(self.run_cli("crack", "preflight", "--spec", str(root / "work_spec.json"), "--strict-prose")[0], 0)

    def test_importing_the_target_has_no_side_effects(self) -> None:
        import importlib
        import os

        before = set(os.listdir(self.tmp))
        module = importlib.reload(crack)
        self.assertTrue(callable(module.register))
        self.assertEqual(set(os.listdir(self.tmp)), before)


if __name__ == "__main__":
    unittest.main()
