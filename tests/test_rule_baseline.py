import copy
import json
import unittest
from pathlib import Path

from baseline.diagnose import diagnose


class RuleBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).resolve().parents[1] / "evidence/06-image-pull-20261213T194810Z/diagnostic"
        cls.snapshots = {
            name: json.loads((folder / f"{name}.json").read_text(encoding="utf-8-sig"))
            for name in ("before", "fault", "after")
        }

    def setUp(self):
        self.fault = copy.deepcopy(self.snapshots["fault"])
        self.pod = next(
            p for p in self.fault["resources"]["pods"]["items"]
            if any(c.get("state", {}).get("waiting", {}).get("reason") in ("ErrImagePull", "ImagePullBackOff")
                   for c in p.get("status", {}).get("containerStatuses", []))
        )
        self.events = [
            e for e in self.fault["resources"]["events"]["items"]
            if e.get("involvedObject", {}).get("uid") == self.pod["metadata"]["uid"]
        ]

    def test_saved_fault_is_identified_despite_unavailable_logs(self):
        result = diagnose(self.fault)
        self.assertFalse(result["input_collection_complete"])
        self.assertEqual(result["status"], "diagnosed")
        self.assertEqual(len(result["findings"]), 1)
        finding = result["findings"][0]
        self.assertEqual(finding["category"], "image_reference_not_found")
        self.assertEqual(finding["deployment_candidate"], "productcatalogservice")
        self.assertEqual(finding["container"], "server")

    def test_before_snapshot_has_no_rule_match(self):
        self.assertEqual(diagnose(self.snapshots["before"])["status"], "no_matching_rule")

    def test_after_snapshot_ignores_retained_fault_events(self):
        self.assertTrue(any(
            "v0.10.7001" in e.get("message", "")
            for e in self.snapshots["after"]["resources"]["events"]["items"]
        ))
        self.assertEqual(diagnose(self.snapshots["after"])["findings"], [])

    def test_same_pod_name_with_different_event_uid_does_not_match(self):
        for event in self.events:
            event["involvedObject"]["uid"] = "different-pod-uid"
        self.assertEqual(diagnose(self.fault)["status"], "abstained")

    def test_authentication_failure_is_not_called_a_missing_image(self):
        for event in self.events:
            event["message"] = 'Failed to pull image "' + self.pod["spec"]["containers"][0]["image"] + '": unauthorized'
        self.assertEqual(diagnose(self.fault)["status"], "abstained")

    def test_event_for_another_container_does_not_match(self):
        for event in self.events:
            event["involvedObject"]["fieldPath"] = "spec.containers{different-container}"
        self.assertEqual(diagnose(self.fault)["status"], "abstained")

    def test_old_event_for_image_with_matching_prefix_does_not_match(self):
        image = self.pod["spec"]["containers"][0]["image"]
        self.pod["spec"]["containers"][0]["image"] = image[:-1]
        self.assertEqual(diagnose(self.fault)["status"], "abstained")

    def test_terminating_failed_pod_is_not_an_active_diagnosis(self):
        self.pod["metadata"]["deletionTimestamp"] = "2026-12-13T20:00:00Z"
        self.assertEqual(diagnose(self.fault)["findings"], [])

    def test_missing_critical_events_is_insufficient_evidence(self):
        self.fault["resources"]["events"] = {"status": "error", "items": []}
        self.assertEqual(diagnose(self.fault)["status"], "insufficient_evidence")

    def test_workload_names_are_not_hardcoded(self):
        for deployment in self.fault["resources"]["deployments"]["items"]:
            if deployment["metadata"]["name"] == "productcatalogservice":
                deployment["metadata"]["name"] = "neutral-service"
                deployment["spec"]["selector"]["matchLabels"] = {"app": "neutral-service"}
        self.pod["metadata"]["labels"]["app"] = "neutral-service"
        self.pod["metadata"]["ownerReferences"][0]["name"] = "neutral-service-abc123"
        self.assertEqual(
            diagnose(self.fault)["findings"][0]["deployment_candidate"],
            "neutral-service"
        )

    def test_ambiguous_deployment_mapping_preserves_only_pod_level_diagnosis(self):
        deployment = next(
            d for d in self.fault["resources"]["deployments"]["items"]
            if d["metadata"]["name"] == "productcatalogservice"
        )
        self.fault["resources"]["deployments"]["items"].append(copy.deepcopy(deployment))
        result = diagnose(self.fault)
        self.assertEqual(result["status"], "diagnosed")
        self.assertIsNone(result["findings"][0]["deployment_candidate"])


if __name__ == "__main__":
    unittest.main()
