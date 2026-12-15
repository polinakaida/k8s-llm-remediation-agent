import copy
import json
import unittest
from pathlib import Path

from eval.verify_recovery import assess


class RecoveryVerificationTests(unittest.TestCase):
    def setUp(self):
        folder = (
            Path(__file__).resolve().parents[1]
            / "evidence/06-image-pull-20261213T194810Z"
        )

        def load(relative):
            return json.loads(
                (folder / relative).read_text(encoding="utf-8-sig")
            )

        self.after = load("diagnostic/after.json")
        self.original = load("ground-truth/original-deployment.json")
        fault = load("diagnostic/fault.json")
        bad = next(
            p for p in fault["resources"]["pods"]["items"]
            if any(
                c.get("state", {}).get("waiting", {}).get("reason")
                in ("ErrImagePull", "ImagePullBackOff")
                for c in p["status"].get("containerStatuses", [])
            )
        )
        self.proposal = {
            "proposal": {"source_pod_uid": bad["metadata"]["uid"]}
        }
        self.deployment = next(
            d for d in self.after["resources"]["deployments"]["items"]
            if d["metadata"]["name"] == "productcatalogservice"
        )
        self.target_pod = next(
            p for p in self.after["resources"]["pods"]["items"]
            if p["metadata"].get("labels", {}).get("app")
            == "productcatalogservice"
        )
        self.journal = [
            {"event": "input_read", "input_sha256": "proposal-hash"},
            {
                "event": "applied",
                "execution_authorised": True,
                "deployment_uid": self.deployment["metadata"]["uid"],
                "deployment_generation": (
                    self.deployment["status"]["observedGeneration"]
                ),
                "recorded_at": self.after["completed_at"],
            },
        ]
        self.http = {
            "status": 200,
            "contains_store_name": True,
            "within_byte_limit": True,
        }

    def checks(self, digest="proposal-hash"):
        return assess(
            self.after, self.original, self.proposal,
            self.journal, self.http, digest,
        )

    def test_valid_repair_passes_all_eighteen_checks(self):
        checks = self.checks()
        self.assertEqual(len(checks), 18)
        self.assertTrue(all(checks.values()))

    def test_snapshot_before_apply_does_not_prove_recovery(self):
        self.after["completed_at"] = "2000-01-01T00:00:00+00:00"
        self.assertFalse(self.checks()["snapshot_taken_after_apply"])

    def test_missing_unapproved_or_uncertain_execution_is_not_confirmed(self):
        original = copy.deepcopy(self.journal)
        for journal in (
            original[:1],
            original + [{"event": "outcome_unknown"}],
            [original[0], original[1] | {"execution_authorised": False}],
        ):
            self.journal = journal
            self.assertFalse(self.checks()["one_confirmed_apply_event"])

    def test_recreated_deployment_fails_identity_checks(self):
        self.deployment["metadata"]["uid"] = "new-uid"
        checks = self.checks()
        self.assertFalse(checks["same_deployment_uid"])
        self.assertFalse(checks["deployment_uid_matches_execution"])

    def test_wrong_template_or_pod_image_fails_verification(self):
        self.deployment["spec"]["template"]["spec"]["containers"][0]["image"] = "wrong-image"
        self.target_pod["spec"]["containers"][0]["image"] = "wrong-image"
        checks = self.checks()
        self.assertFalse(checks["approved_image_restored"])
        self.assertFalse(checks["target_pods_ready_on_approved_image"])

    def test_incomplete_rollout_and_zero_replicas_do_not_pass(self):
        deployment = self.deployment
        for field in ("updatedReplicas", "readyReplicas", "availableReplicas"):
            deployment["status"][field] = 0
        deployment["status"]["observedGeneration"] = 0
        self.assertFalse(all(self.checks().values()))
        deployment["spec"]["replicas"] = 0
        self.assertFalse(self.checks()["desired_replicas_positive"])

    def test_http_error_wrong_page_or_oversized_body_does_not_pass(self):
        for update in (
            {"status": 503},
            {"contains_store_name": False},
            {"within_byte_limit": False},
        ):
            self.http = {
                "status": 200,
                "contains_store_name": True,
                "within_byte_limit": True,
            } | update
            self.assertFalse(all(self.checks().values()))

    def test_mismatched_journal_input_failed_pod_or_partial_reads_do_not_pass(self):
        self.assertFalse(
            self.checks("different-hash")["execution_input_hash_matches"]
        )
        pod = self.target_pod
        pod["metadata"]["uid"] = self.proposal["proposal"]["source_pod_uid"]
        self.assertFalse(self.checks()["failed_pod_removed"])
        for condition in pod["status"]["conditions"]:
            if condition["type"] == "Ready":
                condition["status"] = "False"
        self.assertFalse(self.checks()["target_pods_ready_on_approved_image"])
        self.after["resources"]["pods"]["status"] = "error"
        self.assertFalse(self.checks()["after_capture_complete"])


if __name__ == "__main__":
    unittest.main()
