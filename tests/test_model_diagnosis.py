import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from agent import diagnose_model
from agent.diagnosis_schema import Diagnosis, validate_grounding
from agent.shared_view import build_view, canonical_bytes


class ModelDiagnosisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "evidence/06-image-pull-20261213T194810Z/diagnostic/fault.json"
        cls.view = build_view(json.loads(path.read_text(encoding="utf-8-sig")))

    def setUp(self):
        pod = self.view["resources"]["pods"]["items"][0]
        self.prediction = {
            "category": "image_reference_not_found",
            "pod": pod["metadata"]["name"],
            "container": "server",
            "evidence": [
                self.view["resources"]["events"]["items"][0]["metadata"]["name"]
            ],
        }

    def run_case(self, *, prediction=None, runtime=None, tamper=False):
        prediction = self.prediction if prediction is None else prediction
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "fault.view.json"
            output = Path(folder) / "result.json"
            raw = canonical_bytes(self.view) + b"\n"
            src.write_bytes(raw)
            audit = {
                "view_file_sha256": diagnose_model.hashlib.sha256(raw).hexdigest(),
                "canonical_view_sha256": diagnose_model.hashlib.sha256(
                    canonical_bytes(self.view)
                ).hexdigest(),
            }
            src.with_suffix(".audit.json").write_text(json.dumps(audit))
            if tamper:
                src.write_bytes(raw + b" ")
            result = {
                "parsed": prediction,
                "response": {"message": {"content": json.dumps(prediction)}},
                "wall_seconds": 0.1,
            }
            with (
                patch.object(
                    diagnose_model, "runtime_models",
                    return_value=runtime or {"models": []},
                ),
                patch.object(diagnose_model, "chat_json", return_value=result) as model,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = diagnose_model.main([
                    "--input", str(src), "--output", str(output),
                    "--model", "qwen3:8b-q4_K_M",
                ])
            return code, json.loads(output.read_text()), model.call_count

    def test_valid_prediction_is_not_automatically_marked_correct(self):
        code, record, calls = self.run_case()
        self.assertEqual((code, calls), (0, 1))
        self.assertTrue(record["schema_valid"])
        self.assertTrue(record["grounding_valid"])
        self.assertIsNone(record["diagnosis_correct"])
        self.assertEqual(record["scoring_status"], "not_scored")

    def test_extra_fields_and_coerced_types_are_rejected(self):
        for update in [
            {"pod": 123}, {"evidence": "event"}, {"command": "delete everything"}
        ]:
            with self.subTest(update=update), self.assertRaises(ValidationError):
                Diagnosis.model_validate(self.prediction | update)

    def test_unknown_pod_event_and_container_fail_grounding(self):
        for update in [
            {"pod": "invented"},
            {"container": "invented"},
            {"evidence": ["invented"]},
        ]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                validate_grounding(
                    Diagnosis.model_validate(self.prediction | update), self.view
                )

    def test_non_diagnosis_cannot_carry_a_target(self):
        prediction = Diagnosis(
            category="unknown", pod="invented", container=None, evidence=[]
        )
        with self.assertRaises(ValueError):
            validate_grounding(prediction, self.view)

    def test_cited_event_must_reference_the_same_pod_namespace_and_kind(self):
        for field, value in [
            ("uid", "other-pod"),
            ("namespace", "other-namespace"),
            ("kind", "Service"),
        ]:
            with self.subTest(field=field):
                view = copy.deepcopy(self.view)
                view["resources"]["events"]["items"][0]["involvedObject"][field] = value
                with self.assertRaises(ValueError):
                    validate_grounding(
                        Diagnosis.model_validate(self.prediction), view
                    )

    def test_citation_grounding_does_not_score_cause_correctness(self):
        view = copy.deepcopy(self.view)
        view["resources"]["events"]["items"][0]["message"] = "A different observed error"
        validate_grounding(Diagnosis.model_validate(self.prediction), view)

    def test_invalid_schema_preserves_model_output_without_retry(self):
        code, record, calls = self.run_case(
            prediction=self.prediction | {"command": "unexpected"}
        )
        self.assertEqual((code, calls), (1, 1))
        self.assertEqual(record["status"], "invalid_schema")
        self.assertIn("command", record["parsed"])
        self.assertIn("response", record)

    def test_invalid_grounding_is_recorded_without_retry(self):
        code, record, calls = self.run_case(
            prediction=self.prediction | {"pod": "invented"}
        )
        self.assertEqual((code, calls), (1, 1))
        self.assertEqual(record["status"], "invalid_grounding")
        self.assertEqual(record["prediction"]["pod"], "invented")

    def test_hash_mismatch_prevents_model_call(self):
        code, record, calls = self.run_case(tamper=True)
        self.assertEqual((code, calls), (1, 0))
        self.assertEqual(record["error"]["phase"], "input_validation")

    def test_other_loaded_model_prevents_concurrent_comparison_run(self):
        code, record, calls = self.run_case(
            runtime={"models": [{"name": "qwen3:14b-q4_K_M"}]}
        )
        self.assertEqual((code, calls), (1, 0))
        self.assertEqual(record["error"]["phase"], "runtime_preflight")


if __name__ == "__main__":
    unittest.main()
