"""Gate engine: hash-chained ledger, sealed contracts, frozen submissions, gate-spawned judges and release.

Plane 1 sieves, the rubric and the role text are replaced by small stand-ins so these tests exercise the gate
itself. The judge is a tiny Python script run through the ``cmd`` runner. Release signatures use a real
``ssh-keygen`` and fail loudly when it is missing.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.base import MisenTestCase

from misen import gate
from misen import protocol
from misen import rig as rigmod

JUDGE_SCRIPT = r'''
import json
import os
import re
import sys

prompt = sys.stdin.read()
mode = sys.argv[sys.argv.index("--mode") + 1]
nonce = re.search(r"Nonce: (\w+)", prompt).group(1)
angle = re.search(r"Angle: ([a-z_]+)\.", prompt).group(1)
candidate = next(name for name in sorted(os.listdir(".")) if name.startswith("candidate"))
text = open(candidate, encoding="utf-8").read()
with open(os.environ["JUDGE_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"angle": angle, "mode": mode, "files": sorted(os.listdir("."))}) + "\n")
blocker = [{"category": "CONTRACT_BREACH", "location": "paragraph 1", "detail": "an acceptance item is missing"}]
verdict = {"verdict": "PASS", "summary": "ok", "blockers": [], "minors": [], "nonce": nonce, "angle": angle}
defective = "TODO" in text or "placeholder" in text
if mode == "always-pass":
    verdict["summary"] = "passes everything"
elif defective or mode == "reject" or (mode == "angle-reject" and angle == "craft"):
    verdict.update(verdict="REJECT", summary="defect found", blockers=blocker)
elif mode == "minor":
    verdict["minors"] = [{"location": "paragraph 2", "detail": "rhythm"}]
elif mode == "bad-schema":
    verdict["blockers"] = blocker
elif mode == "no-nonce":
    verdict.pop("nonce")
elif mode == "exit-1":
    sys.exit(1)
print(json.dumps({"model": "judge-model-1", "result": verdict}))
'''

PROSE = "The lamp swung once, and Mara counted the stairs down.\n\nShe did not answer the door.\n"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class GateCase(MisenTestCase):
    """A project folder, stand-in Plane 1 and rubric, and helpers to seal, submit and judge."""

    plane1_ok = True

    def setUp(self) -> None:
        super().setUp()
        self.project = self.tmp / "project"
        (self.project / "drafts").mkdir(parents=True)
        self.plane1_calls: list[dict] = []
        self.rubric_sha = "a" * 64
        self.judge_log = self.tmp / "judge_log.jsonl"
        os.environ["JUDGE_LOG"] = str(self.judge_log)
        self.addCleanup(os.environ.pop, "JUDGE_LOG", None)
        self.judge_script = self.tmp / "judge.py"
        self.judge_script.write_text(JUDGE_SCRIPT, encoding="utf-8")
        for target, kwargs in (
            (gate, {"attribute": "run_plane1", "side_effect": self._plane1}),
            (gate, {"attribute": "load_rubric", "side_effect": lambda kind: ({"id": f"{kind}-stub"}, self.rubric_sha)}),
            (protocol, {"attribute": "role_body", "side_effect": lambda role: f"# {role}\n"}),
        ):
            patcher = mock.patch.object(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _plane1(self, kind: str, path: Path, contract: dict) -> dict:
        data = Path(path).read_bytes()
        self.plane1_calls.append({"kind": kind, "path": Path(path), "sha256": hashlib.sha256(data).hexdigest(),
                                  "writable": os.access(path, os.W_OK)})
        return {"ok": self.plane1_ok, "kind": kind, "report": {"ok": self.plane1_ok}, "inline_allow_tags": []}

    def vault(self) -> Path:
        return gate.load_project(self.project).vault

    def ledger_lines(self) -> list[str]:
        return (self.vault() / "ledger.jsonl").read_text(encoding="utf-8").splitlines()

    def entries(self) -> list[dict]:
        return gate.load_project(self.project).ledger.entries()

    def events(self, name: str) -> list[dict]:
        return [e for e in self.entries() if e["event_type"] == name]

    def contract_file(self, name: str = "contract.json", **changes) -> Path:
        contract = {"kind": "prose", "genre_profile": "thriller", "acceptance": ["Mara counts the stairs."]}
        contract.update(changes)
        path = self.tmp / name
        path.write_text(json.dumps(contract), encoding="utf-8")
        return path

    def seal(self, beat: str = "beat-1", **changes) -> dict:
        return gate.seal_contract(self.project, beat, self.contract_file(**changes))

    def draft(self, text: str = PROSE, name: str = "draft.md") -> Path:
        path = self.project / "drafts" / name
        path.write_bytes(text.encode("utf-8"))
        return path

    def submit(self, text: str = PROSE, beat: str = "beat-1") -> dict:
        return gate.submit(self.project, beat, self.draft(text))

    def runner_cmd(self, mode: str = "pass") -> str:
        return json.dumps([sys.executable, str(self.judge_script), "--mode", mode])

    def judge(self, sha: str, mode: str = "pass", **kwargs) -> dict:
        return gate.judge_run(self.project, sha, runner_cmd=self.runner_cmd(mode), model="m-1", **kwargs)

    def judge_log_rows(self) -> list[dict]:
        if not self.judge_log.exists():
            return []
        return [json.loads(line) for line in self.judge_log.read_text(encoding="utf-8").splitlines()]

    def approved_pass(self, text: str = PROSE, beat: str = "beat-1", **contract) -> str:
        self.seal(beat, **contract)
        sha = self.submit(text, beat)["submission_sha256"]
        self.assertTrue(self.judge(sha)["ok"])
        return sha


class LedgerTamperTest(GateCase):
    def build(self) -> None:
        self.seal()
        self.submit()
        self.submit(PROSE + "A third paragraph.\n")

    def rewrite(self, lines: list[str], newline: bool = True) -> None:
        text = "\n".join(lines) + ("\n" if newline else "")
        (self.vault() / "ledger.jsonl").write_text(text, encoding="utf-8", newline="\n")

    def assert_rejected(self) -> None:
        report = gate.load_project(self.project).ledger.verify()
        self.assertFalse(report["ok"], report)
        code, out, _ = self.run_cli("ledger", "verify", "--project", str(self.project))
        self.assertEqual(code, 2, out)
        self.assertFalse(json.loads(out)["ok"])
        with self.assertRaises(gate.LedgerError) as caught:
            self.entries()
        self.assertEqual(caught.exception.code, 2)

    def test_an_untouched_ledger_verifies_with_exit_0(self):
        self.build()
        code, report = self.run_cli_json("ledger", "verify", "--project", str(self.project))
        self.assertEqual((code, report["ok"], report["entries"]), (0, True, 3))
        self.assertEqual(report["head_sha256"], self.entries()[-1]["entry_sha256"])
        self.assertEqual(self.entries()[0]["prev_entry_sha256"], "0" * 64)

    def test_editing_a_payload_is_detected(self):
        self.build()
        lines = self.ledger_lines()
        entry = json.loads(lines[1])
        entry["payload"]["plane1_passed"] = not entry["payload"]["plane1_passed"]
        lines[1] = rigmod.canonical_json(entry)
        self.rewrite(lines)
        self.assert_rejected()

    def test_editing_and_rehashing_one_entry_breaks_the_next_link(self):
        self.build()
        lines = self.ledger_lines()
        entry = json.loads(lines[1])
        entry["payload"]["attempt_number"] = 7
        entry["entry_sha256"] = gate.entry_digest(entry)
        lines[1] = rigmod.canonical_json(entry)
        self.rewrite(lines)
        self.assert_rejected()
        self.assertTrue(any("does not link" in e for e in gate.load_project(self.project).ledger.verify()["errors"]))

    def test_deleting_a_middle_entry_is_detected(self):
        self.build()
        lines = self.ledger_lines()
        del lines[1]
        self.rewrite(lines)
        self.assert_rejected()

    def test_deleting_the_last_entry_is_detected_through_the_head_anchor(self):
        self.build()
        self.rewrite(self.ledger_lines()[:-1])
        self.assert_rejected()
        errors = gate.load_project(self.project).ledger.verify()["errors"]
        self.assertTrue(any("deleted" in e for e in errors), errors)

    def test_deleting_the_whole_ledger_is_detected(self):
        self.build()
        (self.vault() / "ledger.jsonl").unlink()
        self.assert_rejected()

    def test_reordering_entries_is_detected(self):
        self.build()
        lines = self.ledger_lines()
        lines[1], lines[2] = lines[2], lines[1]
        self.rewrite(lines)
        self.assert_rejected()

    def test_a_partial_write_without_newline_is_detected(self):
        self.build()
        self.rewrite(self.ledger_lines(), newline=False)
        self.assert_rejected()

    def test_non_canonical_formatting_is_detected(self):
        self.build()
        lines = self.ledger_lines()
        lines[0] = json.dumps(json.loads(lines[0]), indent=1).replace("\n", " ")
        self.rewrite(lines)
        self.assert_rejected()

    def test_gate_operations_refuse_to_run_on_a_broken_chain(self):
        self.build()
        lines = self.ledger_lines()
        del lines[0]
        self.rewrite(lines)
        for call in (lambda: gate.submit(self.project, "beat-1", self.draft()),
                     lambda: gate.materialize(self.project),
                     lambda: gate.release(self.project, "novel"),
                     lambda: gate.ledger_objects(self.project)):
            with self.assertRaises(gate.LedgerError):
                call()
        code, _, _ = self.run_cli("materialize", "--project", str(self.project))
        self.assertEqual(code, 2)
        code, _, _ = self.run_cli("submit", "--project", str(self.project), "--beat", "beat-1",
                                  "--candidate", str(self.draft()))
        self.assertEqual(code, 2)

    def test_status_is_read_only_and_reports_a_broken_chain(self):
        self.build()
        self.rewrite(self.ledger_lines()[:-1])
        code, report = self.run_cli_json("ledger", "status", "--project", str(self.project))
        self.assertEqual(code, 2)
        self.assertFalse(report["ok"])
        empty = self.tmp / "empty"
        empty.mkdir()
        code, report = self.run_cli_json("ledger", "status", "--project", str(empty))
        self.assertEqual(code, 2)
        self.assertFalse((empty / "misen_project.json").exists())

    def test_the_vault_never_lives_inside_a_view_folder(self):
        self.seal()
        manifest = json.loads((self.project / "misen_project.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], "misen_project/1")
        vault = self.vault().resolve()
        for view in ("approved", "drafts"):
            self.assertNotIn((self.project / view).resolve(), [vault, *vault.parents])


class ContractSealTest(GateCase):
    def test_seal_records_the_effective_config_digest_and_components(self):
        report = self.seal()
        self.assertEqual(len(report["effective_config_sha256"]), 64)
        self.assertEqual(set(report["config_components"]),
                         {"rights_policy", "genre_profile", "template_profile", "craft_allow_rules",
                          "operator_pubkey_fingerprint"})
        sealed = self.events("CONTRACT_SEALED")[0]
        self.assertEqual(sealed["beat_id"], "beat-1")
        self.assertEqual(sealed["payload"]["effective_config_sha256"], report["effective_config_sha256"])

    def test_a_changed_effective_config_blocks_submission_until_re_sealed(self):
        self.seal()
        original_home = os.environ["MISEN_HOME"]
        self.use_rig_fixture()
        with self.assertRaises(gate.GateError) as caught:
            self.submit()
        self.assertIn("rights_policy", caught.exception.detail["changed"])
        self.assertEqual(self.plane1_calls, [])
        resealed = self.seal()
        self.assertTrue(self.submit()["plane1_passed"])
        self.assertEqual(resealed["attempts"], 0)
        os.environ["MISEN_HOME"] = original_home
        with self.assertRaises(gate.GateError):
            self.submit()

    def test_a_changed_genre_profile_digest_is_a_drift(self):
        self.seal()
        thriller = {"name": "thriller", "changed": True}
        with mock.patch("misen.prose_lint.load_genre_profile", return_value=thriller):
            with self.assertRaises(gate.GateError) as caught:
                self.submit()
        self.assertIn("genre_profile", caught.exception.detail["changed"])

    def test_re_sealing_does_not_reset_the_attempt_count(self):
        self.seal(max_rerolls=3)
        self.submit()
        self.submit(PROSE + "More.\n")
        resealed = self.seal(max_rerolls=3)
        self.assertEqual(resealed["attempts"], 2)
        third = self.submit(PROSE + "Even more.\n")
        self.assertEqual(third["attempt_number"], 3)
        self.assertEqual(len(self.events("CONTRACT_SEALED")), 2)

    def test_re_sealing_cannot_loosen_the_limits_or_escape_quarantine(self):
        self.seal(max_rerolls=2)
        self.submit("one\n")
        self.submit("two\n")
        again = self.seal()
        self.assertEqual((again["max_rerolls"], again["quarantined"]), (2, True))
        with self.assertRaises(gate.GateError) as caught:
            self.seal(max_rerolls=4)
        self.assertIn("rejected", caught.exception.detail)
        with self.assertRaises(gate.GateError) as caught:
            self.submit("three\n")
        self.assertEqual(caught.exception.code, gate.EXIT_QUARANTINED)

    def test_contract_must_match_its_schema_and_beat(self):
        with self.assertRaises(gate.GateError):
            self.seal(kind="audio")
        with self.assertRaises(gate.GateError):
            gate.seal_contract(self.project, "beat-1", self.contract_file(beat_id="beat-2"))
        with self.assertRaises(gate.GateError):
            gate.seal_contract(self.project, "beat-1", self.tmp / "missing.json")

    def test_submitting_to_an_unsealed_beat_is_refused(self):
        self.seal()
        with self.assertRaises(gate.GateError):
            self.submit(beat="beat-2")

    def test_changing_the_operator_key_pin_is_refused(self):
        home = self.use_rig_fixture()
        keygen = shutil.which("ssh-keygen")
        self.assertIsNotNone(keygen, "ssh-keygen is required for the operator key tests")
        key = home / "keys" / "owner"
        key.parent.mkdir(exist_ok=True)
        subprocess.run([keygen, "-q", "-t", "ed25519", "-N", "", "-C", "owner", "-f", str(key)], check=True)
        kind, blob = (home / "keys" / "owner.pub").read_text(encoding="utf-8").split()[:2]
        signers = home / "keys" / "allowed_signers"
        signers.write_text(f'owner namespaces="misen-release-v1" {kind} {blob}\n', encoding="utf-8")
        self.seal()
        signers.unlink()
        with self.assertRaisesRegex(gate.GateError, "fingerprint"):
            self.submit()


class SubmitFreezeTest(GateCase):
    def test_submit_freezes_bytes_read_only_under_their_sha256(self):
        self.seal()
        report = self.submit()
        sha = sha256_text(PROSE)
        self.assertEqual(report["submission_sha256"], sha)
        frozen = self.vault() / "objects" / sha
        self.assertEqual(frozen.read_bytes(), PROSE.encode("utf-8"))
        self.assertFalse(os.access(frozen, os.W_OK))
        self.assertFalse(frozen.stat().st_mode & stat.S_IWUSR)
        self.assertEqual(Path(report["object_path"]), frozen)

    def test_plane1_runs_on_the_frozen_bytes_not_on_the_candidate(self):
        self.seal()
        candidate = self.draft()
        report = gate.submit(self.project, "beat-1", candidate)
        call = self.plane1_calls[0]
        self.assertEqual(call["path"], self.vault() / "objects" / report["submission_sha256"])
        self.assertNotEqual(call["path"], candidate)
        self.assertEqual(call["sha256"], sha256_text(PROSE))
        self.assertFalse(call["writable"])
        candidate.write_bytes(b"edited after the freeze\n")
        self.assertEqual((self.vault() / "objects" / report["submission_sha256"]).read_bytes(), PROSE.encode())

    def test_plane1_outcome_comes_from_the_gate_not_from_the_producer(self):
        self.seal()
        self.plane1_ok = False
        report = self.submit()
        self.assertFalse(report["ok"])
        self.assertFalse(self.events("SUBMISSION_FROZEN")[0]["payload"]["plane1_passed"])
        with self.assertRaisesRegex(gate.GateError, "Plane 1"):
            self.judge(report["submission_sha256"])

    def test_the_ledger_entry_records_the_attempt_and_the_report_hash(self):
        self.seal()
        report = self.submit()
        payload = self.events("SUBMISSION_FROZEN")[0]["payload"]
        self.assertEqual(payload["attempt_number"], 1)
        self.assertEqual(payload["size_bytes"], len(PROSE.encode()))
        report_file = Path(report["plane1_report"])
        self.assertEqual(payload["plane1_report_sha256"], hashlib.sha256(report_file.read_bytes()).hexdigest())

    def test_a_tampered_frozen_object_is_detected_before_judging_and_materializing(self):
        sha = self.seal() and self.submit()["submission_sha256"]
        frozen = self.vault() / "objects" / sha
        os.chmod(frozen, stat.S_IWRITE | stat.S_IREAD)
        frozen.write_text("swapped\n", encoding="utf-8")
        with self.assertRaisesRegex(gate.GateError, "modified"):
            self.judge(sha)

    def test_unregistered_inline_craft_allow_is_rejected(self):
        self.seal()
        tagged = PROSE + '<!-- craft-allow: dialogue_tags reason="intentional" -->\n'
        report = self.submit(tagged)
        self.assertFalse(report["plane1_passed"])
        self.assertEqual(report["unregistered_craft_allow"], ["dialogue_tags"])
        self.assertFalse(report["ok"])
        with self.assertRaisesRegex(gate.GateError, "Plane 1"):
            self.judge(report["submission_sha256"])

    def test_pre_registered_craft_allow_is_accepted(self):
        self.seal(craft_allow_rules=[{"gate": "dialogue_tags", "reason": "voice"}])
        tagged = PROSE + '<!-- craft-allow: dialogue_tags reason="intentional" -->\n'
        report = self.submit(tagged)
        self.assertTrue(report["plane1_passed"], report)
        self.assertEqual(report["unregistered_craft_allow"], [])

    def test_registering_a_tag_after_sealing_changes_the_digest(self):
        first = self.seal()
        second = self.seal(craft_allow_rules=[{"gate": "dialogue_tags", "reason": "voice"}])
        self.assertNotEqual(first["effective_config_sha256"], second["effective_config_sha256"])

    def test_the_real_prose_plane1_also_refuses_unregistered_tags(self):
        self.seal()
        from misen import prose_lint

        with mock.patch.object(gate, "run_plane1", side_effect=lambda k, p, c: prose_lint.plane1(p, c)):
            tagged = PROSE + '<!-- craft-allow: dialogue_tags reason="intentional" -->\n'
            report = self.submit(tagged)
        self.assertFalse(report["plane1_passed"])
        self.assertEqual(report["unregistered_craft_allow"], ["dialogue_tags"])

    def test_submit_cli_exit_codes(self):
        self.seal(max_rerolls=2)
        draft = str(self.draft())
        args = ("submit", "--project", str(self.project), "--beat", "beat-1", "--candidate", draft)
        code, report = self.run_cli_json(*args)
        self.assertEqual((code, report["ok"]), (0, True))
        self.plane1_ok = False
        code, report = self.run_cli_json(*args)
        self.assertEqual((code, report["plane1_passed"]), (1, False))
        code, report = self.run_cli_json(*args)
        self.assertEqual(code, 3)
        self.assertFalse(report["ok"])
        code, _, _ = self.run_cli("submit", "--project", str(self.project), "--beat", "beat-1",
                                  "--candidate", str(self.tmp / "absent.md"))
        self.assertEqual(code, 3)


class QuarantineTest(GateCase):
    def test_quarantine_exits_3_after_max_rerolls_and_blocks_further_submissions(self):
        self.seal(max_rerolls=2)
        self.submit("a\n")
        self.submit("b\n")
        with self.assertRaises(gate.GateError) as caught:
            self.submit("c\n")
        self.assertEqual(caught.exception.code, 3)
        self.assertEqual(gate.EXIT_QUARANTINED, 3)
        code, report = self.run_cli_json("ledger", "status", "--project", str(self.project))
        self.assertEqual(code, 0)
        self.assertTrue(report["beats"]["beat-1"]["quarantined"])
        self.assertEqual(report["beats"]["beat-1"]["attempts"], 2)
        self.assertEqual(len(self.events("SUBMISSION_FROZEN")), 2)

    def test_a_passing_attempt_still_counts_toward_the_limit(self):
        self.seal(max_rerolls=1)
        self.submit("a\n")
        with self.assertRaises(gate.GateError) as caught:
            self.submit("b\n")
        self.assertEqual(caught.exception.code, 3)

    def test_quarantine_is_per_beat(self):
        self.seal("beat-1", max_rerolls=1)
        self.seal("beat-2", max_rerolls=1)
        self.submit("a\n", "beat-1")
        self.assertTrue(self.submit("b\n", "beat-2")["plane1_passed"])

    def test_default_limit_comes_from_the_rig(self):
        self.seal()
        sealed = self.events("CONTRACT_SEALED")[0]["payload"]
        self.assertEqual((sealed["max_rerolls"], sealed["max_judge_calls"]), (5, 6))


class JudgeRunTest(GateCase):
    def test_a_gate_spawned_pass_is_recorded_with_runner_receipts(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        report = self.judge(sha)
        self.assertTrue(report["ok"])
        record = self.events("VERDICT_RECORDED")[0]["payload"]
        self.assertEqual(record["provenance"], "gate-spawned")
        self.assertEqual(record["verdict"], "PASS")
        self.assertEqual(record["runner"], "cmd")
        self.assertEqual(record["runner_path"], shutil.which(sys.executable) or sys.executable)
        self.assertEqual(len(record["runner_sha256"]), 64)
        self.assertEqual(record["model_reported"], "judge-model-1")
        self.assertEqual(record["model_requested"], "m-1")
        self.assertEqual(record["rubric_sha256"], self.rubric_sha)
        self.assertEqual(record["exit_code"], 0)
        self.assertEqual(record["submission_sha256"], sha)

    def test_one_blocker_in_any_angle_rejects(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        report = self.judge(sha, mode="angle-reject", angles=3)
        self.assertFalse(report["ok"])
        self.assertEqual(report["verdict"], "REJECT")
        self.assertGreaterEqual(len(report["blockers"]), 1)
        rows = {row["angle"]: row for row in report["angles"]}
        self.assertEqual(rows["craft"]["verdict"], "REJECT")
        self.assertEqual({rows["contract_fidelity"]["verdict"], rows["continuity"]["verdict"]}, {"PASS"})
        self.assertEqual(report["calls"], 3)
        self.assertEqual(self.events("VERDICT_RECORDED")[0]["payload"]["verdict"], "REJECT")
        self.assertEqual(gate.ledger_objects(self.project), [])

    def test_aggregate_rule_directly(self):
        passing = {"verdict": "PASS", "summary": "s", "blockers": [], "minors": []}
        blocker = {"category": "CRAFT_FAILURE", "location": "p1", "detail": "flat"}
        self.assertEqual(gate.aggregate([passing, dict(passing)])["verdict"], "PASS")
        mixed = gate.aggregate([passing, dict(passing, verdict="REJECT", blockers=[blocker])])
        self.assertEqual((mixed["verdict"], len(mixed["blockers"])), ("REJECT", 1))
        self.assertEqual(gate.aggregate([dict(passing, verdict="REJECT")])["verdict"], "REJECT")

    def test_validate_verdict_rejects_a_pass_with_blockers_and_bad_shapes(self):
        blocker = {"category": "CRAFT_FAILURE", "location": "p1", "detail": "flat"}
        self.assertEqual(gate.validate_verdict({"verdict": "PASS", "summary": "s", "blockers": [], "minors": []}), [])
        self.assertTrue(gate.validate_verdict({"verdict": "PASS", "summary": "s", "blockers": [blocker],
                                               "minors": []}))
        self.assertTrue(gate.validate_verdict({"verdict": "MAYBE", "summary": "s", "blockers": [], "minors": []}))
        self.assertTrue(gate.validate_verdict({"verdict": "PASS", "summary": "s", "blockers": []}))
        self.assertTrue(gate.validate_verdict({"verdict": "PASS", "summary": "s", "blockers": [], "minors": [],
                                               "extra": 1}))

    def test_invalid_judge_output_is_a_recorded_failure_not_a_verdict(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        for mode in ("bad-schema", "no-nonce", "exit-1"):
            report = self.judge(sha, mode=mode)
            self.assertFalse(report["ok"], mode)
            self.assertIsNone(report["verdict"], mode)
        self.assertEqual(self.events("VERDICT_RECORDED"), [])
        self.assertEqual(len(self.events("JUDGE_FAILED")), 3)
        self.assertEqual(gate.ledger_objects(self.project), [])

    def test_judge_call_cap_is_enforced_from_the_ledger(self):
        self.seal(max_judge_calls=1)
        first = self.submit("one\n")["submission_sha256"]
        second = self.submit("two\n")["submission_sha256"]
        self.assertTrue(self.judge(first)["ok"])
        with self.assertRaises(gate.GateError) as caught:
            self.judge(second)
        self.assertEqual(caught.exception.code, gate.EXIT_QUARANTINED)
        self.assertEqual(caught.exception.detail["judge_calls"], 1)
        self.assertEqual(len(self.events("VERDICT_RECORDED")), 1)

    def test_the_cap_counts_angles_and_failed_calls(self):
        self.seal(max_judge_calls=2)
        sha = self.submit()["submission_sha256"]
        with self.assertRaises(gate.GateError):
            self.judge(sha, angles=3)
        self.judge(sha, mode="exit-1")
        self.judge(sha, mode="exit-1")
        with self.assertRaises(gate.GateError):
            self.judge(sha)

    def test_the_judge_sees_only_the_frozen_candidate_contract_and_rubric(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        self.judge(sha)
        verdict_rows = [row for row in self.judge_log_rows() if row["angle"] == "holistic"]
        self.assertEqual(len(verdict_rows), 2)
        allowed = {"candidate.md", "contract.json", "rubric.json", "verdict.schema.json", ".prompt.txt"}
        for row in verdict_rows:
            self.assertLessEqual(set(row["files"]), allowed)
            self.assertIn("candidate.md", row["files"])

    def test_the_cli_runs_a_judge_and_reports_exit_codes(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        code, report = self.run_cli_json("judge", "run", "--project", str(self.project), "--submission", sha[:16],
                                         "--runner-cmd", self.runner_cmd("pass"), "--model", "m-1")
        self.assertEqual((code, report["verdict"]), (0, "PASS"))
        code, report = self.run_cli_json("judge", "run", "--project", str(self.project), "--submission", sha,
                                         "--runner-cmd", self.runner_cmd("reject"))
        self.assertEqual((code, report["verdict"]), (1, "REJECT"))
        code, report = self.run_cli_json("judge", "run", "--project", str(self.project), "--submission", "ffff")
        self.assertEqual(code, 2)

    def test_the_latest_verdict_on_a_submission_decides_approval(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        self.assertTrue(self.judge(sha)["ok"])
        self.assertEqual(len(gate.ledger_objects(self.project)), 1)
        self.assertFalse(self.judge(sha, mode="reject")["ok"])
        self.assertEqual(gate.ledger_objects(self.project), [])


class CanaryTest(GateCase):
    def canaries(self) -> list[dict]:
        return self.events("CANARY_RECORDED")

    def test_a_fresh_canary_is_run_once_and_reused(self):
        self.seal()
        first = self.submit("one\n")["submission_sha256"]
        second = self.submit("two\n")["submission_sha256"]
        self.judge(first)
        self.assertEqual(len(self.canaries()), 1)
        self.assertTrue(self.canaries()[0]["payload"]["passed"])
        self.judge(second)
        self.assertEqual(len(self.canaries()), 1)
        status = gate.canary_status(self.project)
        self.assertEqual([row["fresh"] for row in status["entries"]], [True])

    def test_the_key_follows_runner_hash_model_and_rubric_hash(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        self.judge(sha)
        self.assertEqual(len(self.canaries()), 1)
        gate.judge_run(self.project, sha, runner_cmd=self.runner_cmd("pass"), model="m-2")
        self.assertEqual(len(self.canaries()), 2)
        self.rubric_sha = "b" * 64
        self.judge(sha)
        self.assertEqual(len(self.canaries()), 3)
        with self.judge_script.open("a", encoding="utf-8") as handle:
            handle.write("\nTOUCHED = 1\n")
        self.judge(sha)
        self.assertEqual(len(self.canaries()), 4)
        keys = {c["payload"]["key"] for c in self.canaries()}
        self.assertEqual(len(keys), 4)
        for key in keys:
            self.assertEqual(len(key.split(":")), 3)

    def test_a_stale_canary_is_not_trusted(self):
        (Path(os.environ["MISEN_HOME"]) / "rig.json").write_text(json.dumps(
            {"schema": "misen_rig/1", "schema_version": "1.0", "judge": {"canary_max_age_hours": 1e-9}}),
            encoding="utf-8")
        self.seal()
        sha = self.submit()["submission_sha256"]
        self.judge(sha)
        with self.assertRaisesRegex(gate.GateError, "no fresh canary"):
            self.judge(sha, auto_canary=False)

    def test_a_judge_that_passes_the_defective_probe_is_not_trusted(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        with self.assertRaises(gate.GateError) as caught:
            self.judge(sha, mode="always-pass")
        self.assertEqual(caught.exception.code, gate.EXIT_FAIL)
        self.assertFalse(self.canaries()[0]["payload"]["passed"])
        self.assertEqual(self.events("VERDICT_RECORDED"), [])

    def test_canary_cli(self):
        code, report = self.run_cli_json("canary", "run", "--kind", "prose", "--runner-cmd", self.runner_cmd("pass"))
        self.assertEqual((code, report["ok"]), (0, True))
        code, report = self.run_cli_json("canary", "status")
        self.assertEqual(code, 0)
        self.assertTrue(report["entries"][0]["fresh"])
        code, report = self.run_cli_json("canary", "run", "--kind", "prose",
                                         "--runner-cmd", self.runner_cmd("always-pass"))
        self.assertEqual((code, report["ok"]), (1, False))


class HostReportedTest(GateCase):
    def verdict_file(self, verdict: str = "PASS") -> Path:
        path = self.tmp / "host_verdict.json"
        blockers = [] if verdict == "PASS" else [{"category": "CRAFT_FAILURE", "location": "p1", "detail": "flat"}]
        path.write_text(json.dumps({"verdict": verdict, "summary": "host review", "blockers": blockers,
                                    "minors": []}), encoding="utf-8")
        return path

    def test_host_verdicts_preview_with_dev_but_never_count_otherwise(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        report = gate.judge_import_host(self.project, sha, self.verdict_file())
        self.assertEqual(report["provenance"], "host-reported")
        self.assertEqual(report["calls"], 0)
        self.assertEqual(gate.ledger_objects(self.project), [])
        self.assertEqual(len(gate.ledger_objects(self.project, dev=True)), 1)
        self.assertEqual(gate.materialize(self.project)["beats"], [])
        dev = gate.materialize(self.project, dev=True)
        self.assertEqual([b["provenance"] for b in dev["beats"]], ["host-reported"])
        self.assertTrue(dev["dev"])

    def test_release_refuses_a_host_reported_pass_without_a_signature(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        gate.judge_import_host(self.project, sha, self.verdict_file())
        with self.assertRaises(gate.GateError) as caught:
            gate.release(self.project, "novel")
        reasons = [b["reason"] for b in caught.exception.detail["beats"]]
        self.assertTrue(any("signature" in r for r in reasons), reasons)
        self.assertIn("signing_payload", caught.exception.detail)

    def test_an_import_of_a_reject_or_an_unfrozen_submission_is_refused(self):
        self.seal()
        sha = self.submit()["submission_sha256"]
        report = gate.judge_import_host(self.project, sha, self.verdict_file("REJECT"))
        self.assertFalse(report["ok"])
        with self.assertRaises(gate.GateError):
            gate.judge_import_host(self.project, "0" * 64, self.verdict_file())
        invalid = self.tmp / "invalid.json"
        invalid.write_text(json.dumps({"verdict": "PASS", "summary": "s", "blockers": [
            {"category": "CRAFT_FAILURE", "location": "p1", "detail": "flat"}], "minors": []}), encoding="utf-8")
        with self.assertRaises(gate.GateError):
            gate.judge_import_host(self.project, sha, invalid)


class MaterializeTest(GateCase):
    def test_materialize_rebuilds_approved_from_the_ledger_and_wipes_manual_copies(self):
        sha = self.approved_pass()
        approved = self.project / "approved"
        approved.mkdir()
        (approved / "beat-9.md").write_text("forged approval\n", encoding="utf-8")
        (approved / "beat-1.md").write_text("edited approval\n", encoding="utf-8")
        locked = approved / "locked.md"
        locked.write_text("read only\n", encoding="utf-8")
        os.chmod(locked, stat.S_IREAD)
        report = gate.materialize(self.project)
        self.assertEqual(sorted(p.name for p in approved.iterdir()), ["beat-1.md", "manifest.json"])
        self.assertEqual((approved / "beat-1.md").read_bytes(), PROSE.encode())
        manifest = json.loads((approved / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["beats"][0]["sha256"], sha)
        self.assertEqual(manifest["ledger_head_sha256"], self.entries()[-1]["entry_sha256"])
        self.assertEqual(report["ledger_seq"], len(self.entries()))
        self.assertFalse(manifest["dev"])

    def test_forged_copies_do_not_reach_the_objects_targets_read(self):
        sha = self.approved_pass()
        approved = self.project / "approved"
        approved.mkdir()
        (approved / "beat-2.md").write_text("forged\n", encoding="utf-8")
        rows = gate.ledger_objects(self.project)
        self.assertEqual([(r["beat_id"], r["sha256"], r["provenance"]) for r in rows],
                         [("beat-1", sha, "gate-spawned")])
        self.assertEqual(set(rows[0]), {"beat_id", "sha256", "kind", "object_path", "provenance"})

    def test_rejected_and_unjudged_submissions_are_not_materialized(self):
        self.seal("beat-1")
        self.seal("beat-2")
        self.seal("beat-3")
        self.judge(self.submit("good\n", "beat-1")["submission_sha256"])
        self.judge(self.submit("bad\n", "beat-2")["submission_sha256"], mode="reject")
        self.submit("never judged\n", "beat-3")
        names = [b["beat_id"] for b in gate.materialize(self.project)["beats"]]
        self.assertEqual(names, ["beat-1"])

    def test_a_reseal_with_a_new_contract_retires_the_old_approval(self):
        self.approved_pass()
        self.seal(acceptance=["A different requirement."])
        self.assertEqual(gate.ledger_objects(self.project), [])
        self.assertEqual(gate.materialize(self.project)["beats"], [])

    def test_materialize_cli(self):
        self.approved_pass()
        code, report = self.run_cli_json("materialize", "--project", str(self.project))
        self.assertEqual(code, 0)
        self.assertEqual([b["beat_id"] for b in report["beats"]], ["beat-1"])


class ReleaseTest(GateCase):
    def setUp(self) -> None:
        super().setUp()
        patcher = mock.patch.object(gate, "_build_release_fn", return_value=self.stub_build)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def stub_build(objects: list[dict], root: Path, out_dir: Path) -> dict:
        (out_dir / "book.md").write_text("\n".join(o["beat_id"] for o in objects), encoding="utf-8")
        return {"ok": True, "files": ["book.md"], "beats": len(objects)}

    def test_release_writes_a_manifest_with_the_ledger_head(self):
        self.approved_pass()
        stale = self.project / "release" / "novel"
        stale.mkdir(parents=True)
        (stale / "left_over.txt").write_text("x", encoding="utf-8")
        report = gate.release(self.project, "novel")
        manifest = json.loads((stale / "release_manifest.json").read_text(encoding="utf-8"))
        head = self.entries()[-1]["entry_sha256"]
        self.assertEqual(manifest["ledger_head_sha256"], head)
        self.assertEqual(manifest["ledger_seq"], len(self.entries()))
        self.assertEqual(manifest["target"], "novel")
        self.assertEqual([b["provenance"] for b in manifest["beats"]], ["gate-spawned"])
        self.assertIsNone(manifest["signature"])
        self.assertTrue((stale / "book.md").is_file())
        self.assertFalse((stale / "left_over.txt").exists())
        self.assertEqual(report["ledger_head_sha256"], head)

    def test_release_refuses_while_a_required_beat_has_no_pass(self):
        self.approved_pass()
        self.seal("beat-2")
        with self.assertRaises(gate.GateError) as caught:
            gate.release(self.project, "novel")
        self.assertEqual([b["beat_id"] for b in caught.exception.detail["beats"]], ["beat-2"])
        self.seal("beat-3", required=False)
        with self.assertRaises(gate.GateError):
            gate.release(self.project, "novel")

    def test_optional_beats_do_not_block_release(self):
        self.approved_pass()
        self.seal("beat-2", required=False)
        report = gate.release(self.project, "novel")
        self.assertEqual([b["beat_id"] for b in report["beats"]], ["beat-1"])

    def test_release_cli_and_unknown_target(self):
        self.approved_pass()
        code, report = self.run_cli_json("release", "--project", str(self.project), "--target", "novel")
        self.assertEqual((code, report["ok"]), (0, True))
        code, _, _ = self.run_cli("release", "--project", str(self.project), "--target", "novel",
                                  "--allowed-signers", str(self.tmp / "x"))
        self.assertEqual(code, 2)
        with self.assertRaises(gate.GateError):
            gate.release(self.project, "audiobook")


class SignedReleaseTest(GateCase):
    """Owner signatures are checked with the real ``ssh-keygen -Y verify -n misen-release-v1``."""

    def setUp(self) -> None:
        super().setUp()
        self.keygen = rigmod.load_rig().tool("ssh_keygen")
        if not self.keygen:
            self.fail("ssh-keygen is required for the signed release tests and was not found on PATH")
        self.home = self.use_rig_fixture()
        self.keys = self.home / "keys"
        self.keys.mkdir(exist_ok=True)
        self.owner = self.new_key("owner")
        signers = [self.public_line(self.owner)]
        (self.keys / "allowed_signers").write_text("\n".join(signers) + "\n", encoding="utf-8")
        patcher = mock.patch.object(gate, "_build_release_fn", return_value=ReleaseTest.stub_build)
        patcher.start()
        self.addCleanup(patcher.stop)

    def new_key(self, name: str) -> Path:
        key = self.keys / name
        subprocess.run([self.keygen, "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)], check=True)
        return key

    def public_line(self, key: Path, principal: str = "owner") -> str:
        kind, blob = Path(str(key) + ".pub").read_text(encoding="utf-8").split()[:2]
        return f'{principal} namespaces="misen-release-v1" {kind} {blob}'

    def sign(self, key: Path, payload: str, name: str = "head.txt", namespace: str = "misen-release-v1") -> Path:
        target = self.tmp / name
        target.write_bytes(payload.encode("ascii"))
        sig = Path(str(target) + ".sig")
        sig.unlink(missing_ok=True)
        subprocess.run([self.keygen, "-Y", "sign", "-f", str(key), "-n", namespace, str(target)],
                       check=True, capture_output=True)
        return sig

    def host_only_project(self) -> dict:
        self.seal()
        sha = self.submit()["submission_sha256"]
        verdict = self.tmp / "host.json"
        verdict.write_text(json.dumps({"verdict": "PASS", "summary": "host", "blockers": [], "minors": []}),
                           encoding="utf-8")
        gate.judge_import_host(self.project, sha, verdict)
        return gate.ledger_status(self.project)

    def test_the_key_is_pinned_when_the_project_is_created(self):
        self.seal()
        manifest = json.loads((self.project / "misen_project.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest["operator_pubkey_fingerprint"].startswith("SHA256:"))
        self.assertEqual(manifest["vault_scope"], "ring1")
        self.assertTrue(str(self.vault()).startswith(str(self.home)))

    def test_a_valid_owner_signature_releases_a_host_reported_pass(self):
        status = self.host_only_project()
        sig = self.sign(self.owner, status["signing_payload"])
        report = gate.release(self.project, "novel", ssh_sig=sig)
        self.assertTrue(report["ok"])
        self.assertEqual(report["signature"]["principal"], "owner")
        manifest = json.loads((self.project / "release" / "novel" / "release_manifest.json").read_text("utf-8"))
        self.assertEqual(manifest["ledger_head_sha256"], status["head_sha256"])
        self.assertEqual([b["provenance"] for b in manifest["beats"]], ["host-reported"])
        self.assertEqual(manifest["signature"]["allowed_signers_fingerprint"],
                         json.loads((self.project / "misen_project.json").read_text("utf-8"))[
                             "operator_pubkey_fingerprint"])

    def test_the_signature_is_bound_to_the_ledger_head(self):
        status = self.host_only_project()
        sig = self.sign(self.owner, status["signing_payload"])
        self.seal("beat-2", required=False)
        with self.assertRaisesRegex(gate.GateError, "does not verify"):
            gate.release(self.project, "novel", ssh_sig=sig)

    def test_a_signature_over_other_bytes_or_another_namespace_is_refused(self):
        status = self.host_only_project()
        wrong_payload = self.sign(self.owner, status["signing_payload"].replace("seq=", "seq=9"), "other.txt")
        with self.assertRaises(gate.GateError):
            gate.release(self.project, "novel", ssh_sig=wrong_payload)
        wrong_namespace = self.sign(self.owner, status["signing_payload"], "ns.txt", namespace="something-else")
        with self.assertRaises(gate.GateError):
            gate.release(self.project, "novel", ssh_sig=wrong_namespace)

    def test_a_signature_from_a_key_that_is_not_allowed_is_refused(self):
        status = self.host_only_project()
        stranger = self.new_key("stranger")
        sig = self.sign(stranger, status["signing_payload"])
        with self.assertRaisesRegex(gate.GateError, "allowed signer"):
            gate.release(self.project, "novel", ssh_sig=sig)

    def test_a_replaced_allowed_signers_file_does_not_match_the_pinned_key(self):
        status = self.host_only_project()
        stranger = self.new_key("stranger")
        forged = self.tmp / "forged_signers"
        forged.write_text(self.public_line(stranger) + "\n", encoding="utf-8")
        sig = self.sign(stranger, status["signing_payload"])
        with self.assertRaisesRegex(gate.GateError, "pinned"):
            gate.release(self.project, "novel", ssh_sig=sig, allowed_signers=forged)

    def test_a_missing_signature_file_is_refused(self):
        self.host_only_project()
        with self.assertRaisesRegex(gate.GateError, "not found"):
            gate.release(self.project, "novel", ssh_sig=self.tmp / "absent.sig")

    def test_gate_spawned_beats_release_without_any_signature(self):
        self.approved_pass()
        self.assertTrue(gate.release(self.project, "novel")["ok"])

    def test_status_exposes_the_exact_payload_to_sign(self):
        status = self.host_only_project()
        expected = gate.signing_payload(status["project_id"], status["head_sha256"], status["entries"])
        self.assertEqual(status["signing_payload"].encode("ascii"), expected)
        target = self.tmp / "payload.txt"
        code, _ = self.run_cli_json("ledger", "status", "--project", str(self.project), "--payload-out", str(target))
        self.assertEqual(code, 0)
        self.assertEqual(target.read_bytes(), expected)


class JudgePromptTest(MisenTestCase):
    """The judge prompt is built from the real role documents: no stand-in for the role text here."""

    def test_the_prompt_opens_with_the_role_document_body(self):
        bundle = gate.Bundle(root=self.tmp, candidate=self.tmp / "candidate.md", crops=[], manifest_sha256="0" * 64)
        for kind, role in gate.JUDGE_ROLE.items():
            with self.subTest(kind=kind):
                prompt = gate.build_prompt(kind, bundle, gate.HOLISTIC, "n0nce", {"id": "stub"})
                body = protocol.role_info(role)["body"].strip()
                self.assertTrue(body)
                self.assertTrue(prompt.startswith(body + "\n\n## This review\n"))
                self.assertFalse(prompt.startswith("---"))
                self.assertIn("Nonce: n0nce", prompt)


if __name__ == "__main__":
    unittest.main()
