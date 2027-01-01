"""Tests for crack_direct 3-file compilation, platform UTF-16/title gates, hook tournament, and schemas."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from tests.base import MisenTestCase

from misen import rig as rigmod
from misen.targets import crack, crack_direct

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
WEBP_BYTES = b"RIFF\x1c\x00\x00\x00WEBPVP8L" + b"\x00" * 16

RULES_MD = """# 규칙

- narrative_structure: story_circle_8
- commercial_archetype: snack_entry_target_core
- ledger_tokens: 법인카드, 계약서 사본

## 사건 연쇄

| id | present_cast | inciting_event | resolution_trigger | interlocking_trigger | goal | climax |
| --- | --- | --- | --- | --- | --- | --- |
| B01 | 지수, 다현 | 야근 중 법인카드 영수증 분실 | 팀장 단톡방 알림이 울린다 | 팀장 단톡방 알림이 울린다 | 영수증 위치를 먼저 확인한다 | false |
| B02 | 다현, 하윤 | 팀장 단톡방 알림이 울린다 | 계약서 사본이 스캔기에 걸린다 | 계약서 사본이 스캔기에 걸린다 | 수정본 서명 전 진위를 가린다 | true |
"""

CHARACTERS_MD = """# 등장인물

| id | name | role | speech_register |
| --- | --- | --- | --- |
| C1 | 지수 | 전략기획 팀장 | 짧은 반말 |
| C2 | 다현 | 디자인 파트장 | 차분한 존댓말 |
| C3 | 하윤 | 법무팀 대리 | 건조한 존댓말 |
"""

SETTING_DICT_MD = """# 설정 사전

## address_rules
- 지수는 이용자를 후배 호칭으로 부른다.
- 다현은 이용자에게 존댓말을 유지한다.

## relationship_milestones
- 1단계: 같은 팀 긴급 대응 동료
- 2단계: 야근 공범

## modern_landmarks
- 14층 회의실: 유리벽과 복합기
- 지하 1층 편의점: 밤 11시 교대

## asymmetric_secrets
- 지수는 지난 분기 집행 영수증을 일부러 보류했다.
- 하윤은 원본 계약서 사본을 따로 보관한다.

## present_cast
- B01: 지수, 다현
- B02: 다현, 하윤
"""


def write_json(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def minimal_direct_package(**overrides) -> dict:
    pkg = {
        "schema": "crack_package/1",
        "front_door": {
            "target": "남성향",
            "title": "팀장님, 법인카드?",
            "one_line_intro": "야근 밤, 영수증이 사라졌다",
            "tags": ["오피스", "미스터리", "현대물", "심리전", "직장", "동료", "비밀", "선택", "관계", "도시"],
            "safety_rating": "safe",
        },
        "story_prompt": (
            "## 세계\n서울 도심 사무실이다. 등장인물은 모두 성인이다.\n"
            "법인카드 영수증과 계약서 사본을 둘러싼 야근 대응극이다.\n"
            "## 규칙\n유저의 대사·내면·결정을 대신 쓰지 마라.\n"
        ),
        "detail_description": "[🖼️ 2장 / 👤 2명]\n야근 밤, 법인카드 영수증이 사라졌다.\n팀장과 파트장이 같은 시간에 회의실 문을 연다.",
        "starting_sets": [
            {
                "id": "main",
                "name": "야근 회의실",
                "opening": "14층 회의실 복합기가 멈췄다.\n**지수** | \"법인카드 영수증, 네 책상에서 봤는데?\"",
                "prompt": "지수는 단답형으로 이용자를 압박한다. 다현은 계약서 사본을 챙긴다.",
                "recommended_questions": [
                  "영수증 봉투를 꺼내 보인다",
                  "복합기 로그부터 확인한다",
                  "다현의 시선을 따라간다",
                ],
            }
        ],
        "keywordbook": [
            {"name": "라운지", "keywords": ["휴게실"], "prompt": "14층 유리벽 회의 공간이다.", "always_on": True},
            {"name": "지수", "keywords": ["팀장"], "prompt": "전략기획 팀장 지수다."},
        ],
        "image_triggers": [
            {"trigger": "지수_보고", "asset_id": "jisoo_meeting"},
            {"trigger": "복도_야간", "asset_id": "meeting_room_night"},
        ],
        "image_slots": [
            {
                "asset_id": "jisoo_meeting",
                "block": "A",
                "character": "지수",
                "outfit": "네이비 재킷",
                "action": "서류 확인",
                "camera": "허리샷",
                "emotion_archetype": "경계",
            },
            {
                "asset_id": "meeting_room_night",
                "block": "C",
                "kind": "stage_banner",
                "cast_count": 0,
                "location_id": "office_14f",
            },
        ],
    }
    pkg.update(overrides)
    return pkg


def gate_row(report: dict, gid: str) -> dict:
    return next(g for g in report["gates"] if g["id"] == gid)


def make_title_pool(count: int = 30) -> list[str]:
    base = [
        "팀장님, 법인카드?",
        "옆집 누나, 들켰다!",
        "대표님과 야근 계약",
        "비상계단 14층의 룰",
        "선배, 월세 나눠요~",
        "맞선남 옆자리 여사친",
        "옥상 편의점의 공범",
        "신입의 두 번째 계약",
        "룸메의 새벽 알바!",
        "변호사님, 차단 해제?",
        "엘리베이터 정전 3분",
        "결혼식 하객의 거래",
        "전남친 대신 상사님",
        "오피스텔 502호 문",
        "퇴사 직전 마지막 밤",
    ]
    out = list(base)
    idx = 1
    while len(out) < count:
        out.append(f"팀장님과 {idx}층 회의")
        idx += 1
    return out[:count]


class DirectParsingTests(MisenTestCase):
    def stage_direct_dir(self, name: str = "direct", *, rules: str = RULES_MD,
                         characters: str = CHARACTERS_MD, setting: str = SETTING_DICT_MD,
                         pkg: dict | None = None) -> Path:
        root = self.tmp / name
        root.mkdir(parents=True, exist_ok=True)
        (root / "RULES.md").write_text(rules, encoding="utf-8")
        (root / "CHARACTERS.md").write_text(characters, encoding="utf-8")
        (root / "SETTING_DICT.md").write_text(setting, encoding="utf-8")
        write_json(root / "crack_package.json", pkg if pkg is not None else minimal_direct_package())
        return root

    def test_parses_three_files_into_scene_cards_ir(self) -> None:
        root = self.stage_direct_dir()
        parsed = crack_direct.parse_direct_work_dir(root)
        self.assertTrue(parsed["ok"], parsed["errors"])
        cards = parsed["cards"]
        self.assertEqual(cards["schema"], "scene_cards/1")
        self.assertEqual(cards["mode"], "crack_direct")
        self.assertEqual(cards["narrative_structure"], "story_circle_8")
        self.assertEqual(len(cards["cast"]), 3)
        self.assertEqual([s["id"] for s in cards["scenes"]], ["B01", "B02"])
        self.assertEqual(cards["scenes"][0]["present_cast"], ["지수", "다현"])
        self.assertTrue(cards["scenes"][1]["climax"])
        self.assertIn("법인카드", cards["ledger_tokens"])
        self.assertTrue(parsed["settings"]["ok"])
        self.assertTrue(parsed["interlocking"]["ok"])

    def test_rejects_missing_setting_dict_sections(self) -> None:
        incomplete = "## address_rules\n- 존댓말 유지\n"
        root = self.stage_direct_dir(setting=incomplete)
        parsed = crack_direct.parse_direct_work_dir(root)
        self.assertFalse(parsed["ok"])
        self.assertIn("relationship_milestones", parsed["settings"]["missing_sections"])
        self.assertIn("modern_landmarks", parsed["settings"]["missing_sections"])
        self.assertIn("asymmetric_secrets", parsed["settings"]["missing_sections"])
        self.assertIn("present_cast", parsed["settings"]["missing_sections"])

    def test_rejects_empty_setting_dict_section(self) -> None:
        with_empty = SETTING_DICT_MD.replace("- B01: 지수, 다현\n- B02: 다현, 하윤\n", "")
        root = self.stage_direct_dir(setting=with_empty)
        parsed = crack_direct.parse_direct_work_dir(root)
        self.assertFalse(parsed["ok"])
        self.assertEqual(parsed["settings"]["empty_sections"], ["present_cast"])

    def test_rejects_disconnected_interlocking_beats(self) -> None:
        broken_rules = RULES_MD.replace(
            "| B02 | 다현, 하윤 | 팀장 단톡방 알림이 울린다 |",
            "| B02 | 다현, 하윤 | 다음날 공항에서 우연히 마주친다 |",
        )
        root = self.stage_direct_dir(rules=broken_rules)
        parsed = crack_direct.parse_direct_work_dir(root)
        self.assertFalse(parsed["ok"])
        self.assertFalse(parsed["interlocking"]["ok"])
        self.assertEqual(parsed["interlocking"]["disconnected"][0]["reason"], "disconnected_reset")

    def test_rejects_invalid_narrative_structure(self) -> None:
        bad_rules = RULES_MD.replace("story_circle_8", "random_outline_99")
        root = self.stage_direct_dir(rules=bad_rules)
        parsed = crack_direct.parse_direct_work_dir(root)
        self.assertFalse(parsed["ok"])
        self.assertTrue(any("narrative_structure" in err for err in parsed["errors"]))

    def test_compile_direct_and_cli_export_work_spec(self) -> None:
        root = self.stage_direct_dir()
        out_spec = self.tmp / "out" / "work_spec.json"
        out_report = self.tmp / "out" / "report.json"
        code, report = self.run_cli_json(
            "crack", "compile-direct",
            "--work-dir", str(root),
            "--crack", str(root / "crack_package.json"),
            "--out", str(out_spec),
            "--report", str(out_report),
        )
        self.assertEqual(code, 0, report)
        self.assertTrue(out_spec.is_file())
        self.assertTrue(out_report.is_file())
        spec = json.loads(out_spec.read_text(encoding="utf-8"))
        self.assertEqual(spec["schema_version"], "work_spec/1")
        self.assertEqual(spec["provenance"]["mode"], "crack_direct")
        self.assertEqual(spec["front_door"]["title"], "팀장님, 법인카드?")


class DirectInvariantsAndLimitsTests(MisenTestCase):
    def direct_cards(self) -> dict:
        return {
            "schema": "scene_cards/1",
            "mode": "crack_direct",
            "cast": [{"id": "C1", "name": "지수"}, {"id": "C2", "name": "다현"}],
            "ledger_tokens": ["법인카드", "계약서 사본"],
            "scenes": [
                {"id": "B01", "present_cast": ["지수", "다현"], "climax": True},
            ],
        }

    def test_crack_direct_skips_i5_i6_i8_with_explicit_receipts(self) -> None:
        report = crack.compile_check(self.direct_cards(), "소설 원고 무시", minimal_direct_package())
        self.assertTrue(report["ok"], report["s1_issues"])
        for gid in ("I5_zero_novel_sequel", "I6_disaster_dilemma_levers", "I8_decision_fork_unscripted"):
            row = gate_row(report, gid)
            self.assertEqual(row["status"], "SKIP_BY_MODE")
            self.assertTrue(row["ok"])

    def test_crack_direct_still_enforces_i1_i2_i3_i4_i7(self) -> None:
        cards = self.direct_cards()
        cases = {
            "I1_utf16_caps": lambda p: p.update(story_prompt=p["story_prompt"] + "가" * 5001),
            "I2_keywordbook_simultaneous": lambda p: (
                p["keywordbook"].extend({"name": f"중복{i}", "keywords": ["회의"], "prompt": f"메모 {i}"} for i in range(5)),
                p.update(test_utterances=["회의를 시작한다"]),
            ),
            "I3_trigger_bijection_and_clones": lambda p: p["image_triggers"].append({"trigger": "유령_장면", "asset_id": "ghost"}),
            "I4_no_user_ghostwriting": lambda p: p["starting_sets"][0].update(
                opening=p["starting_sets"][0]["opening"] + "\n당신은 고개를 끄덕이며 카드를 받아 들었다."
            ),
            "I7_ledger_tokens_in_crack": lambda p: (
                p.update(story_prompt=p["story_prompt"].replace("계약서 사본", "다른 문서")),
                p["starting_sets"][0].update(prompt=p["starting_sets"][0]["prompt"].replace("계약서 사본", "다른 문서")),
            ),
        }
        for gid, mutate in cases.items():
            with self.subTest(gate=gid):
                pkg = minimal_direct_package()
                mutate(pkg)
                report = crack.compile_check(cards, None, pkg)
                self.assertFalse(report["ok"])
                self.assertEqual(gate_row(report, gid)["status"], "FAIL")

    def test_platform_profile_caps_and_utf16_hard_error(self) -> None:
        profile = crack.load_platform_profile()
        self.assertEqual(profile["spec_house_limits"]["custom_template_chars"], 5000)
        self.assertEqual(profile["spec_house_limits"]["template_warn_chars"], 4250)
        self.assertEqual(crack.template_limits(profile), (5000, 4250, 4250))
        self.assertIn("hook_tournament", profile["ops_gates"])
        self.assertNotIn("commercial_archetypes", profile["ops_gates"])
        self.assertEqual(profile["ops_gates"]["front_door_title"]["allowed_punctuation"], ":·-()?!,~'")

        spec = crack.build_work_spec(self.direct_cards(), minimal_direct_package())
        spec["custom_template"] = "가" * 4999 + "😀"
        self.assertEqual(len(spec["custom_template"]), 5000)
        self.assertEqual(crack.utf16_len(spec["custom_template"]), 5001)
        report, code = crack.run_preflight(spec, self.tmp, profile=profile)
        self.assertEqual(code, 1)
        self.assertTrue(any("5,000" in e or "5000" in e for e in report["errors"]), report["errors"])

    def test_title_punctuation_and_profile_driven_length_caps(self) -> None:
        profile = copy.deepcopy(crack.load_platform_profile())
        pkg = minimal_direct_package()
        pkg["front_door"]["title"] = "팀장님, 법인카드?!~'ok'"
        spec = crack.build_work_spec(self.direct_cards(), pkg)
        report, _ = crack.spec_report(spec, profile=profile)
        self.assertTrue(report["ok"], report["errors"])

        profile["ops_gates"]["front_door_title"]["male_sim_max_chars"] = 8
        errors, warnings, _ = crack.front_door_findings(spec["front_door"], spec["custom_template"], spec["keywordbook"], profile)
        self.assertEqual(errors, [])
        self.assertTrue(any("8자" in w for w in warnings), warnings)

        profile["ops_gates"]["front_door_title"]["female_min_chars"] = 10
        profile["ops_gates"]["front_door_title"]["female_max_chars"] = 12
        female_front = {**spec["front_door"], "target": "여성향", "title": "짧은제목"}
        _, f_short_warn, _ = crack.front_door_findings(female_front, spec["custom_template"], spec["keywordbook"], profile)
        self.assertTrue(any("10자 이상" in w for w in f_short_warn), f_short_warn)

        female_long = {**spec["front_door"], "target": "여성향", "title": "가" * 13}
        _, f_long_warn, _ = crack.front_door_findings(female_long, spec["custom_template"], spec["keywordbook"], profile)
        self.assertTrue(any("12자 이하" in w for w in f_long_warn), f_long_warn)

    def test_build_release_handles_crack_direct(self) -> None:
        root = self.tmp / "release_src"
        root.mkdir()
        write_json(root / "scene_cards.json", self.direct_cards())
        write_json(root / "crack_package.json", minimal_direct_package())
        obj_dir = root / "objects"
        obj_dir.mkdir()
        (obj_dir / "jisoo_meeting.bin").write_bytes(WEBP_BYTES)
        (obj_dir / "meeting_room_night.bin").write_bytes(PNG_BYTES)
        objects = [
            {"beat_id": "jisoo_meeting", "kind": "visual", "object_path": str(obj_dir / "jisoo_meeting.bin"),
             "sha256": rigmod.sha256_bytes(WEBP_BYTES)},
            {"beat_id": "meeting_room_night", "kind": "visual", "object_path": str(obj_dir / "meeting_room_night.bin"),
             "sha256": rigmod.sha256_bytes(PNG_BYTES)},
        ]
        out = root / "release"
        result = crack.build_release(objects, root, out)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mode"], "crack_direct")
        self.assertEqual(
            set(result["skipped_gates"]),
            {"I5_zero_novel_sequel", "I6_disaster_dilemma_levers", "I8_decision_fork_unscripted"},
        )
        self.assertFalse(result["manuscript_checked"])


class HookTournamentAndSchemaTests(MisenTestCase):
    def test_hook_audit_enforces_pool_size_stems_and_bans(self) -> None:
        small = crack_direct.audit_title_tournament(["팀장님, 법인카드?"], "남성향")
        self.assertFalse(small["ok"])
        self.assertTrue(any("30" in e for e in small["errors"]), small["errors"])

        pool = make_title_pool(30)
        pool[0] = "심야 기억의 문"
        report = crack_direct.audit_title_tournament(pool, "남성향", extra_ban_list=("문",))
        self.assertTrue(report["ok"], report["errors"])
        self.assertGreaterEqual(report["metrics"]["abstract_stem_hits"], 1)
        flagged = next(row for row in report["candidates"] if row["title"] == "심야 기억의 문")
        self.assertFalse(flagged["passed"])
        self.assertTrue(any(i.startswith("abstract_stem:") for i in flagged["issues"]))
        self.assertTrue(any(i.startswith("banned_term:") for i in flagged["issues"]))

    def test_hook_audit_cli(self) -> None:
        titles_path = self.tmp / "titles.txt"
        titles_path.write_text("\n".join(make_title_pool(30)) + "\n", encoding="utf-8")
        code, report = self.run_cli_json("crack", "hook-audit", "--titles-file", str(titles_path))
        self.assertEqual(code, 0, report)
        self.assertEqual(report["metrics"]["unique_count"], 30)

        short_code, short_report = self.run_cli_json(
            "crack", "hook-audit", "--titles-file", str(titles_path), "--min-candidates", "35"
        )
        self.assertEqual(short_code, 1)
        self.assertEqual(short_report["metrics"]["min_candidates"], 35)

    def test_schemas_support_crack_direct_and_conditional_manifest(self) -> None:
        scene_schema = rigmod.load_schema("scene_cards")
        self.assertIn("crack_direct", scene_schema["properties"]["mode"]["enum"])
        scene_props = scene_schema["properties"]["scenes"]["items"]["properties"]
        self.assertIn("present_cast", scene_props)
        self.assertIn("climax", scene_props)
        self.assertIn("interlocking_trigger", scene_props)
        direct_cards = {
            "schema": "scene_cards/1",
            "mode": "crack_direct",
            "narrative_structure": "story_circle_8",
            "scenes": [{"id": "B01", "present_cast": ["지수"], "climax": True, "interlocking_trigger": "알림"}],
        }
        self.assertEqual(rigmod.validate_schema(direct_cards, scene_schema), [])

        manifest_schema = rigmod.load_schema("project_manifest")
        self.assertIn("crack_direct", manifest_schema["properties"]["mode"]["enum"])
        self.assertIn("snack_entry_target_core", manifest_schema["properties"]["commercial_archetype"]["enum"])
        self.assertNotIn("nlm_vault", manifest_schema["required"])
        self.assertIn("stage_locations", manifest_schema["properties"])
        self.assertNotIn("stage_locations", manifest_schema["required"])
        self.assertEqual(manifest_schema["if"]["properties"]["mode"]["const"], "crack_direct")
        self.assertEqual(set(manifest_schema["else"]["required"]), {"nlm_vault"})
        self.assertNotIn("stage_locations", manifest_schema["else"]["required"])


if __name__ == "__main__":
    unittest.main()
