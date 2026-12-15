import copy
import unittest
from unittest.mock import Mock

from kubernetes import client

from safety.live_checks import LiveCheckDenied, resolve_live
from safety.policy import CATALOGUE, RestoreImage


def owner(kind, name, uid):
    return [{
        "apiVersion": "apps/v1",
        "kind": kind,
        "name": name,
        "uid": uid,
        "controller": True,
    }]


class LiveCheckTests(unittest.TestCase):
    def setUp(self):
        bad = CATALOGUE["approved_image"] + "001"
        self.proposal = RestoreImage(
            action="restore_approved_image",
            context=CATALOGUE["context"],
            namespace="boutique",
            deployment="productcatalogservice",
            container="server",
            image=CATALOGUE["approved_image"],
            expected_current_image=bad,
            source_pod="fault-pod",
            source_pod_uid="pod-uid",
        )
        self.pod = {
            "metadata": {
                "name": "fault-pod",
                "namespace": "boutique",
                "uid": "pod-uid",
                "ownerReferences": owner("ReplicaSet", "fault-rs", "rs-uid"),
            },
            "spec": {"containers": [{"name": "server", "image": bad}]},
            "status": {
                "phase": "Pending",
                "containerStatuses": [{
                    "name": "server",
                    "state": {"waiting": {"reason": "ImagePullBackOff"}},
                }],
            },
        }
        self.rs = {
            "metadata": {
                "name": "fault-rs",
                "namespace": "boutique",
                "uid": "rs-uid",
                "ownerReferences": owner(
                    "Deployment", "productcatalogservice", "dep-uid"
                ),
            },
            "spec": {
                "template": {
                    "spec": {"containers": [{"name": "server", "image": bad}]}
                }
            },
        }
        self.deployment = {
            "metadata": {
                "name": "productcatalogservice",
                "namespace": "boutique",
                "uid": "dep-uid",
                "resourceVersion": "123",
                "generation": 2,
            },
            "spec": {
                "replicas": 1,
                "template": {
                    "spec": {"containers": [{"name": "server", "image": bad}]}
                },
            },
            "status": {"observedGeneration": 2},
        }
        self.core = Mock(spec=client.CoreV1Api)
        self.apps = Mock(spec=client.AppsV1Api)
        self.core.read_namespaced_pod.return_value = self.pod
        self.apps.read_namespaced_replica_set.return_value = self.rs
        self.apps.read_namespaced_deployment.return_value = self.deployment

    def check(self, proposal=None):
        return resolve_live(
            proposal or self.proposal,
            self.core,
            self.apps,
            lambda value: value,
        )

    def test_valid_chain_binds_uid_resource_version_and_container_index(self):
        binding = self.check()
        self.assertEqual(binding["pod_uid"], "pod-uid")
        self.assertEqual(binding["replica_set_uid"], "rs-uid")
        self.assertEqual(binding["deployment_uid"], "dep-uid")
        self.assertEqual(binding["deployment_resource_version"], "123")
        self.assertEqual(binding["container_index"], 0)
        self.apps.patch_namespaced_deployment.assert_not_called()

    def test_recreated_pod_is_rejected_before_following_owners(self):
        self.pod["metadata"]["uid"] = "replacement-pod"
        with self.assertRaisesRegex(LiveCheckDenied, "resource_uid_mismatch"):
            self.check()
        self.apps.read_namespaced_replica_set.assert_not_called()

    def test_recreated_replica_set_is_rejected_before_deployment_read(self):
        self.rs["metadata"]["uid"] = "replacement-rs"
        with self.assertRaisesRegex(LiveCheckDenied, "resource_uid_mismatch"):
            self.check()
        self.apps.read_namespaced_deployment.assert_not_called()

    def test_recreated_deployment_is_rejected(self):
        self.deployment["metadata"]["uid"] = "replacement-deployment"
        with self.assertRaisesRegex(LiveCheckDenied, "resource_uid_mismatch"):
            self.check()

    def test_terminating_resources_are_rejected(self):
        for resource in (self.pod, self.rs, self.deployment):
            resource["metadata"]["deletionTimestamp"] = "2026-12-15T16:00:00Z"
            with self.assertRaisesRegex(
                LiveCheckDenied, "resource_is_terminating"
            ):
                self.check()
            del resource["metadata"]["deletionTimestamp"]

    def test_owner_cannot_redirect_to_another_deployment(self):
        self.rs["metadata"]["ownerReferences"][0]["name"] = "different-deployment"
        with self.assertRaisesRegex(
            LiveCheckDenied, "deployment_owner_mismatch"
        ):
            self.check()
        self.apps.read_namespaced_deployment.assert_not_called()

    def test_changed_image_at_any_layer_is_rejected(self):
        for containers in (
            self.pod["spec"]["containers"],
            self.rs["spec"]["template"]["spec"]["containers"],
            self.deployment["spec"]["template"]["spec"]["containers"],
        ):
            original = containers[0]["image"]
            containers[0]["image"] = "unexpected-image"
            with self.assertRaisesRegex(
                LiveCheckDenied, "current_image_changed"
            ):
                self.check()
            containers[0]["image"] = original

    def test_container_without_active_image_pull_failure_is_rejected(self):
        self.pod["status"]["containerStatuses"][0]["state"] = {"running": {}}
        with self.assertRaisesRegex(
            LiveCheckDenied, "image_pull_failure_not_active"
        ):
            self.check()

    def test_unready_deployment_configuration_is_rejected(self):
        original = copy.deepcopy(self.deployment)
        for section, field, value in (
            ("spec", "paused", True),
            ("spec", "replicas", 0),
            ("status", "observedGeneration", 1),
            ("metadata", "resourceVersion", ""),
        ):
            self.deployment.clear()
            self.deployment.update(copy.deepcopy(original))
            self.deployment[section][field] = value
            with self.subTest(field=field):
                with self.assertRaises(LiveCheckDenied):
                    self.check()

    def test_out_of_scope_proposal_is_rejected_before_any_api_read(self):
        proposal = RestoreImage.model_validate(
            self.proposal.model_dump() | {"namespace": "default"}
        )
        with self.assertRaisesRegex(LiveCheckDenied, "static_policy_denied"):
            self.check(proposal)
        self.core.read_namespaced_pod.assert_not_called()


if __name__ == "__main__":
    unittest.main()
