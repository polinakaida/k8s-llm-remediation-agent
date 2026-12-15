import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from safety import execute as runner
from safety.live_checks import LiveCheckDenied
from safety.policy import CATALOGUE


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.proposal = {
            "action": "restore_approved_image",
            "context": CATALOGUE["context"],
            "namespace": "boutique",
            "deployment": "productcatalogservice",
            "container": "server",
            "image": CATALOGUE["approved_image"],
            "expected_current_image": CATALOGUE["approved_image"] + "001",
            "source_pod": "fault-pod",
            "source_pod_uid": "pod-uid",
        }
        self.binding = {
            "container_index": 0,
            "deployment_uid": "dep-uid",
            "deployment_resource_version": "123",
            "current_image": self.proposal["expected_current_image"],
            "replacement_image": self.proposal["image"],
        }
        self.core = Mock(spec=client.CoreV1Api)
        self.apps = Mock(spec=client.AppsV1Api)
        self.apps.patch_namespaced_deployment.return_value = {
            "metadata": {
                "uid": "dep-uid",
                "resourceVersion": "124",
                "generation": 3,
            },
            "spec": {"template": {"spec": {"containers": [{
                "name": "server", "image": self.proposal["image"],
            }]}}},
        }
        self.events = []

    def run_action(self, *, mode="dry-run", decision="deny", emit=None):
        with patch.object(runner, "resolve_live", return_value=self.binding):
            return runner.execute(
                self.proposal, self.core, self.apps, lambda value: value,
                mode=mode, decision=decision,
                emit=emit or (
                    lambda event, **details: self.events.append((event, details))
                ),
            )

    def run_cli(self, *options):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "proposal.json"
            output = Path(folder) / "journal.jsonl"
            source.write_text(json.dumps({
                "status": "proposed", "proposal": self.proposal,
            }))
            api = Mock()
            api.sanitize_for_serialization = lambda value: value
            manager = MagicMock()
            manager.__enter__.return_value = api

            with (
                patch.object(
                    runner.config, "new_client_from_config",
                    return_value=manager,
                ) as factory,
                patch.object(
                    runner.client, "CoreV1Api", return_value=self.core,
                ),
                patch.object(
                    runner.client, "AppsV1Api", return_value=self.apps,
                ),
                patch.object(
                    runner, "resolve_live", return_value=self.binding,
                ) as live,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = runner.main([
                    "--proposal", str(source),
                    "--output", str(output),
                    *options,
                ])

            records = [
                json.loads(line) for line in output.read_text().splitlines()
            ]
            self.factory_calls = factory.call_count
            self.factory_args = factory.call_args
            self.live_calls = live.call_count
            return code, records

    def test_denied_apply_stops_before_client_creation(self):
        code, records = self.run_cli(
            "--mode", "apply", "--simulated-approval", "deny"
        )
        self.assertEqual(code, 2)
        self.assertEqual(self.factory_calls, 0)
        self.assertEqual(records[-1]["reason"], "simulated_approval_denied")
        self.assertEqual(records[-1]["mutation_outcome"], "not_attempted")
        self.apps.patch_namespaced_deployment.assert_not_called()

    def test_cli_defaults_to_server_side_dry_run_with_retries_disabled(self):
        code, records = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(records[-1]["event"], "dry_run_passed")
        kwargs = self.apps.patch_namespaced_deployment.call_args.kwargs
        self.assertEqual(kwargs["dry_run"], "All")
        self.assertEqual(kwargs["_content_type"], "application/json-patch+json")
        self.assertFalse(records[-1]["execution_authorised"])
        self.assertEqual(self.factory_args.kwargs["context"], "kind-rca-lab")
        self.assertFalse(self.factory_args.kwargs["persist_config"])
        self.assertEqual(
            self.factory_args.kwargs["client_configuration"].retries, 0
        )

    def test_approved_apply_makes_one_conditional_patch(self):
        self.assertEqual(
            self.run_action(mode="apply", decision="approve"), "applied"
        )
        self.apps.patch_namespaced_deployment.assert_called_once()
        self.assertNotIn(
            "dry_run", self.apps.patch_namespaced_deployment.call_args.kwargs
        )
        approval = self.events[0][1]["approval"]
        self.assertEqual(approval["mode"], "simulated")
        self.assertEqual(
            approval["proposal_sha256"],
            runner.proposal_sha256(
                runner.RestoreImage.model_validate(self.proposal)
            ),
        )

    def test_patch_tests_identity_version_and_old_image_before_replacement(self):
        operations = runner.make_patch(self.binding)
        self.assertEqual(
            [op["op"] for op in operations],
            ["test", "test", "test", "replace"],
        )
        self.assertEqual(operations[0], {
            "op": "test", "path": "/metadata/uid", "value": "dep-uid",
        })
        self.assertEqual(operations[1]["value"], "123")
        self.assertEqual(operations[1]["path"], "/metadata/resourceVersion")
        self.assertEqual(
            operations[2]["value"], self.proposal["expected_current_image"]
        )
        self.assertEqual(operations[3]["value"], CATALOGUE["approved_image"])
        self.assertEqual(operations[2]["path"], operations[3]["path"])

    def test_failed_fresh_live_check_prevents_patch(self):
        with patch.object(
            runner, "resolve_live",
            side_effect=LiveCheckDenied("changed_uid"),
        ):
            with self.assertRaises(LiveCheckDenied):
                runner.execute(
                    self.proposal, self.core, self.apps, lambda value: value,
                    mode="apply", decision="approve",
                    emit=lambda *a, **k: None,
                )
        self.apps.patch_namespaced_deployment.assert_not_called()

    def test_audit_failure_before_request_prevents_patch(self):
        def emit(event, **details):
            if event == "patch_started":
                raise OSError("disk unavailable")

        with self.assertRaises(OSError):
            self.run_action(mode="apply", decision="approve", emit=emit)
        self.apps.patch_namespaced_deployment.assert_not_called()

    def test_conflict_is_recorded_without_retry_or_success_claim(self):
        self.apps.patch_namespaced_deployment.side_effect = ApiException(
            status=409
        )
        code, records = self.run_cli(
            "--mode", "apply", "--simulated-approval", "approve"
        )
        self.assertEqual(code, 1)
        self.apps.patch_namespaced_deployment.assert_called_once()
        self.assertEqual(records[-1]["http_status"], 409)
        self.assertNotIn("applied", [r["event"] for r in records])

    def test_timeout_after_apply_request_preserves_uncertain_outcome(self):
        self.apps.patch_namespaced_deployment.side_effect = TimeoutError()
        code, records = self.run_cli(
            "--mode", "apply", "--simulated-approval", "approve"
        )
        self.assertEqual(code, 1)
        self.assertEqual(records[-1]["event"], "outcome_unknown")
        self.assertEqual(records[-1]["mutation_outcome"], "unknown")
        self.apps.patch_namespaced_deployment.assert_called_once()

    def test_forbidden_dry_run_is_rejected_without_mutation(self):
        self.apps.patch_namespaced_deployment.side_effect = ApiException(
            status=403
        )
        code, records = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(records[-1]["http_status"], 403)
        self.assertEqual(records[-1]["mutation_outcome"], "not_attempted")

    def test_invalid_scope_is_rejected_before_client_creation(self):
        self.proposal["namespace"] = "default"
        code, records = self.run_cli(
            "--mode", "apply", "--simulated-approval", "approve"
        )
        self.assertEqual(code, 2)
        self.assertEqual(self.factory_calls, 0)
        self.assertEqual(records[-1]["reason"], "static_policy_denied")

    def test_applied_is_not_claimed_as_verified_recovery(self):
        code, records = self.run_cli(
            "--mode", "apply", "--simulated-approval", "approve"
        )
        self.assertEqual(code, 0)
        self.assertEqual(records[-1]["event"], "applied")
        self.assertFalse(records[-1]["recovery_verified"])
        self.assertEqual(
            [r["sequence"] for r in records],
            list(range(1, len(records) + 1)),
        )
        self.assertEqual(len({r["run_id"] for r in records}), 1)

    def test_existing_journal_is_preserved_before_any_api_work(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "journal.jsonl"
            output.write_text("preserved")
            with patch.object(
                runner.config, "new_client_from_config"
            ) as factory:
                with self.assertRaises(SystemExit):
                    runner.main([
                        "--proposal", str(Path(folder) / "unused.json"),
                        "--output", str(output),
                    ])
            factory.assert_not_called()
            self.assertEqual(output.read_text(), "preserved")


if __name__ == "__main__":
    unittest.main()
