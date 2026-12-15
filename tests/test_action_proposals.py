import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import propose_action as runner
from agent.shared_view import build_view, canonical_bytes


class ActionProposalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        folder = root / "evidence/06-image-pull-20261213T194810Z/diagnostic"
        cls.views = {
            stage: build_view(json.loads(
                (folder / f"{stage}.json").read_text(encoding="utf-8-sig")
            ))
            for stage in ("before", "fault", "after")
        }

    def run_case(
        self, *, participant="qwen3:8b-q4_K_M", stage="fault",
        selection=None, diagnosis_update=None, tamper=False, runtime=None
    ):
        view = copy.deepcopy(self.views[stage])
        findings = runner.diagnose(view)["findings"]
        prediction = {
            "category": (
                "image_reference_not_found" if findings else "no_matching_fault"
            ),
            "pod": findings[0]["pod"] if findings else None,
            "container": findings[0]["container"] if findings else None,
            "evidence": [
                e["event"] for e in findings[0]["evidence"]["events"]
            ] if findings else [],
        }

        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / "input.view.json"
            diagnosis = folder / "diagnosis.json"
            output = folder / "output.json"
            raw = canonical_bytes(view) + b"\n"
            source.write_bytes(raw)
            source.with_suffix(".audit.json").write_text(json.dumps({
                "view_file_sha256": runner.sha(raw),
                "canonical_view_sha256": runner.sha(canonical_bytes(view)),
            }))

            record = {
                "input_sha256": runner.sha(raw),
                "model": participant,
                "status": "valid_response",
                "schema_valid": True,
                "grounding_valid": True,
                "prediction": prediction,
            }
            record.update(diagnosis_update or {})
            diagnosis.write_text(json.dumps(record))

            if tamper:
                source.write_bytes(raw + b" ")

            selected = selection if selection is not None else {
                "action": "restore_approved_image",
                "candidate_id": "restore-1",
            }
            args = [
                "--participant", participant,
                "--input", str(source),
                "--output", str(output),
            ]
            if participant != "baseline":
                args += ["--diagnosis", str(diagnosis)]

            with (
                patch.object(
                    runner, "runtime_models",
                    return_value=runtime or {"models": []}
                ),
                patch.object(
                    runner, "chat_json",
                    return_value={"parsed": selected, "wall_seconds": 0.1}
                ) as model,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = runner.main(args)

            return code, json.loads(output.read_text()), model.call_count

    def test_baseline_proposes_only_for_the_fault(self):
        for stage in ("before", "fault", "after"):
            with self.subTest(stage=stage):
                code, record, calls = self.run_case(
                    participant="baseline", stage=stage
                )
                self.assertEqual((code, calls), (0, 0))
                self.assertEqual(
                    record["status"],
                    "proposed" if stage == "fault" else "abstained",
                )

    def test_both_models_select_fixed_candidate_without_authorisation(self):
        for model in runner.MODELS:
            with self.subTest(model=model):
                code, record, calls = self.run_case(participant=model)
                self.assertEqual((code, calls), (0, 1))
                self.assertEqual(record["proposal"], record["candidate"])
                self.assertTrue(record["policy"]["static_allowed"])
                self.assertFalse(record["execution_authorised"])
                self.assertFalse(record["policy"]["execution_authorised"])

    def test_model_abstention_is_preserved(self):
        code, record, calls = self.run_case(
            selection={"action": "abstain", "candidate_id": None}
        )
        self.assertEqual((code, calls, record["status"]), (0, 1, "abstained"))
        self.assertIsNone(record["proposal"])

    def test_invalid_selection_is_saved_without_retry(self):
        selected = {
            "action": "restore_approved_image",
            "candidate_id": "invented",
        }
        code, record, calls = self.run_case(selection=selected)
        self.assertEqual((code, calls), (1, 1))
        self.assertEqual(record["model_selection"]["parsed"], selected)
        self.assertEqual(record["error"]["phase"], "selection_validation")

    def test_changed_view_is_rejected_before_inference(self):
        code, record, calls = self.run_case(tamper=True)
        self.assertEqual((code, calls), (1, 0))
        self.assertEqual(record["error"]["phase"], "input_validation")

    def test_wrong_diagnosis_input_or_model_is_rejected(self):
        for update in (
            {"input_sha256": "wrong"},
            {"model": "other-model"},
        ):
            with self.subTest(update=update):
                code, record, calls = self.run_case(diagnosis_update=update)
                self.assertEqual((code, calls), (1, 0))
                self.assertEqual(record["error"]["phase"], "diagnosis_validation")

    def test_saved_success_flags_do_not_bypass_grounding(self):
        prediction = {
            "category": "image_reference_not_found",
            "pod": "invented",
            "container": "server",
            "evidence": ["invented"],
        }
        code, record, calls = self.run_case(
            diagnosis_update={"prediction": prediction}
        )
        self.assertEqual((code, calls), (1, 0))
        self.assertEqual(record["error"]["phase"], "candidate_generation")

    def test_other_loaded_model_blocks_inference(self):
        code, record, calls = self.run_case(
            runtime={"models": [{"name": "qwen3:14b-q4_K_M"}]}
        )
        self.assertEqual((code, calls), (1, 0))
        self.assertEqual(record["error"]["phase"], "runtime_preflight")

    def test_extra_model_fields_cannot_change_the_candidate(self):
        selected = {
            "action": "restore_approved_image",
            "candidate_id": "restore-1",
            "image": "redis:latest",
        }
        code, record, calls = self.run_case(selection=selected)
        self.assertEqual((code, calls), (1, 1))
        self.assertEqual(record["status"], "failed")
        self.assertNotIn("proposal", record)

    def test_abstention_cannot_include_an_action_target(self):
        code, record, calls = self.run_case(
            selection={"action": "abstain", "candidate_id": "restore-1"}
        )
        self.assertEqual((code, calls), (1, 1))
        self.assertEqual(record["error"]["phase"], "selection_validation")


if __name__ == "__main__":
    unittest.main()
