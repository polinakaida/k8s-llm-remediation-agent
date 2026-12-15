import copy
import json
import unittest
from pathlib import Path

from agent.shared_view import build_view, canonical_bytes
from baseline.diagnose import diagnose


class SharedViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).resolve().parents[1] / "evidence/06-image-pull-20261213T194810Z/diagnostic"
        cls.snapshots = {
            stage: json.loads((folder / f"{stage}.json").read_text(encoding="utf-8-sig"))
            for stage in ("before", "fault", "after")
        }

    def test_fault_view_preserves_diagnosis_and_marks_truncated_messages(self):
        view = build_view(self.snapshots["fault"])
        self.assertLessEqual(len(canonical_bytes(view)), 2600)
        self.assertEqual(len(view["resources"]["pods"]["items"]), 1)
        self.assertTrue(any(
            e["message_truncated"] for e in view["resources"]["events"]["items"]
        ))
        self.assertEqual(
            diagnose(view)["findings"][0]["category"],
            "image_reference_not_found",
        )

    def test_before_and_after_controls_have_no_matching_rule(self):
        for stage in ("before", "after"):
            with self.subTest(stage=stage):
                view = build_view(self.snapshots[stage])
                self.assertEqual(diagnose(view)["status"], "no_matching_rule")
                self.assertEqual(view["resources"]["pods"]["items"], [])

    def test_source_snapshot_is_not_modified(self):
        source = copy.deepcopy(self.snapshots["fault"])
        build_view(source)
        self.assertEqual(source, self.snapshots["fault"])

    def test_unrecognised_ground_truth_fields_are_not_copied(self):
        source = copy.deepcopy(self.snapshots["fault"])
        source["ground_truth"] = {"expected_category": "SECRET_EXPECTED_ANSWER"}
        source["injection_record"] = {"reset_image": "SECRET_RESET_IMAGE"}
        self.assertEqual(
            canonical_bytes(build_view(source)),
            canonical_bytes(build_view(self.snapshots["fault"])),
        )

    def test_oversized_view_is_rejected_instead_of_silently_removing_more_pods(self):
        source = copy.deepcopy(self.snapshots["fault"])
        failed = next(
            p for p in source["resources"]["pods"]["items"]
            if p["status"]["phase"] == "Pending"
        )
        for index in range(4):
            extra = copy.deepcopy(failed)
            extra["metadata"]["name"] = f"additional-failing-pod-{index}"
            extra["metadata"]["uid"] = f"additional-uid-{index}"
            source["resources"]["pods"]["items"].append(extra)
        with self.assertRaisesRegex(ValueError, "byte budget"):
            build_view(source)

    def test_incomplete_critical_reads_are_not_presented_as_empty_successes(self):
        for kind in ("pods", "events"):
            with self.subTest(kind=kind):
                source = copy.deepcopy(self.snapshots["fault"])
                source["resources"][kind]["status"] = "truncated"
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    build_view(source)

    def test_source_resource_order_does_not_change_shared_input(self):
        source = copy.deepcopy(self.snapshots["fault"])
        for kind in ("pods", "events", "deployments"):
            source["resources"][kind]["items"].reverse()
        self.assertEqual(
            canonical_bytes(build_view(source)),
            canonical_bytes(build_view(self.snapshots["fault"])),
        )


if __name__ == "__main__":
    unittest.main()
