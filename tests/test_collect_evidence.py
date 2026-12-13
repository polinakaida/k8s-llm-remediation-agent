"""Offline checks for evidence loss and misleading collection success."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from kubernetes import client
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException

from agent import collect_evidence as collector


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.api_client = client.ApiClient()
        self.addCleanup(self.api_client.close)
        self.core = Mock(spec=client.CoreV1Api)
        self.apps = Mock(spec=client.AppsV1Api)
        self.discovery = Mock(spec=client.DiscoveryV1Api)
        self.pod = client.V1Pod(
            metadata=client.V1ObjectMeta(
                name="cart-test", namespace="boutique", uid="pod-1",
                annotations={"example": "metadata history is not diagnostic evidence"},
            ),
            spec=client.V1PodSpec(containers=[client.V1Container(name="server", image="example:v1")]),
            status=client.V1PodStatus(container_statuses=[client.V1ContainerStatus(
                name="server", image="example:v1", image_id="example@sha256:123",
                ready=True, restart_count=0,
            )]),
        )
        self.core.list_namespaced_pod.return_value = client.V1PodList(
            items=[self.pod], metadata=client.V1ListMeta(resource_version="1"),
        )
        self.core.list_namespaced_service.return_value = client.V1ServiceList(items=[])
        self.core.list_namespaced_event.return_value = client.CoreV1EventList(items=[])
        self.apps.list_namespaced_deployment.return_value = client.V1DeploymentList(items=[])
        self.discovery.list_namespaced_endpoint_slice.return_value = client.V1EndpointSliceList(items=[])
        self.core.read_namespaced_pod_log.return_value = "2026-12-13T19:00:00Z request succeeded\n"

    def capture(self):
        with (
            patch.object(collector.client, "CoreV1Api", return_value=self.core),
            patch.object(collector.client, "AppsV1Api", return_value=self.apps),
            patch.object(collector.client, "DiscoveryV1Api", return_value=self.discovery),
            patch.object(collector, "source_revision", return_value={"git_commit": "test"}),
        ):
            return collector.collect(self.api_client, context="kind-rca-lab", namespace="boutique")

    def test_healthy_capture_has_bounded_namespaced_reads_and_no_metadata_history(self):
        result = self.capture()
        self.assertTrue(result["complete"])
        self.core.list_namespaced_pod.assert_called_once_with(
            "boutique", limit=200, _request_timeout=(5, 15),
        )
        self.core.read_namespaced_pod_log.assert_called_once_with(
            "cart-test", "boutique", container="server", previous=False,
            tail_lines=100, since_seconds=600, limit_bytes=8192,
            timestamps=True, _request_timeout=(5, 15),
        )
        self.assertNotIn("annotations", result["resources"]["pods"]["items"][0]["metadata"])
        self.assertEqual(result["metrics"]["status"], "not_collected")

    def test_forbidden_resource_read_is_partial_evidence_not_an_empty_success(self):
        self.apps.list_namespaced_deployment.side_effect = ApiException(status=403, reason="Forbidden")
        result = self.capture()
        self.assertFalse(result["complete"])
        self.assertEqual(result["resources"]["deployments"]["error"]["http_status"], 403)
        self.assertEqual(len(result["resources"]["pods"]["items"]), 1)

    def test_continuation_token_marks_truncation(self):
        self.core.list_namespaced_pod.return_value.metadata._continue = "next-page"
        result = self.capture()
        self.assertFalse(result["complete"])
        self.assertEqual(result["resources"]["pods"]["status"], "truncated")

    def test_unavailable_pods_are_not_misreported_as_an_empty_healthy_namespace(self):
        self.core.list_namespaced_pod.side_effect = ApiException(status=404, reason="Not Found")
        result = self.capture()
        self.assertFalse(result["complete"])
        self.assertEqual(result["resources"]["pods"]["status"], "error")
        self.core.read_namespaced_pod_log.assert_not_called()

    def test_missing_previous_logs_preserve_current_logs_and_report_failure(self):
        self.pod.status.container_statuses[0].restart_count = 1
        self.core.read_namespaced_pod_log.side_effect = [
            "current logs\n", ApiException(status=400, reason="previous logs unavailable"),
        ]
        result = self.capture()
        self.assertFalse(result["complete"])
        self.assertEqual(result["logs"][0]["text"], "current logs\n")
        self.assertTrue(result["logs"][1]["previous"])
        self.assertEqual(result["logs"][1]["error"]["http_status"], 400)

    def test_init_container_logs_are_collected(self):
        self.pod.spec.init_containers = [client.V1Container(name="wait-for-frontend", image="busybox")]
        result = self.capture()
        self.assertEqual(len(result["logs"]), 2)
        self.assertEqual(result["logs"][1]["container_kind"], "init")

    def test_oversized_multibyte_log_response_is_bounded_and_json_serializable(self):
        self.core.read_namespaced_pod_log.return_value = "\u20ac" * 10000
        result = self.capture()
        entry = result["logs"][0]
        self.assertLessEqual(len(entry["text"].encode("utf-8")), 8192)
        self.assertTrue(entry["at_limit"])
        json.dumps(result, ensure_ascii=False)

    def test_existing_snapshot_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            collector.write_evidence(path, {"original": True})
            with self.assertRaises(FileExistsError):
                collector.write_evidence(path, {"original": False})
            self.assertEqual(json.loads(path.read_text()), {"original": True})

    def test_missing_context_fails_without_falling_back_or_creating_snapshot(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            collector.config, "new_client_from_config", side_effect=ConfigException("missing context"),
        ) as load, patch("sys.stderr"):
            path = Path(directory) / "evidence.json"
            result = collector.main([
                "--context", "missing", "--namespace", "boutique", "--output", str(path),
            ])
            self.assertEqual(result, 1)
            load.assert_called_once_with(context="missing", persist_config=False)
            self.assertFalse(path.exists())

    def test_partial_capture_is_saved_with_exit_code_two(self):
        self.apps.list_namespaced_deployment.side_effect = ApiException(status=403, reason="Forbidden")
        evidence = self.capture()
        with tempfile.TemporaryDirectory() as directory, patch.object(
            collector.config, "new_client_from_config",
        ), patch.object(collector, "collect", return_value=evidence), patch("sys.stdout"):
            path = Path(directory) / "evidence.json"
            result = collector.main([
                "--context", "kind-rca-lab", "--namespace", "boutique", "--output", str(path),
            ])
            self.assertEqual(result, 2)
            saved = json.loads(path.read_text())
            self.assertFalse(saved["complete"])
            self.assertEqual(saved["resources"]["deployments"]["error"]["http_status"], 403)


if __name__ == "__main__":
    unittest.main()
