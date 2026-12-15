"""Check real API access; patches are test-only server-side dry-runs."""

import argparse
import hashlib
import json
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

CONTEXT, NAMESPACE = "kind-rca-lab", "boutique"
TIMEOUT = (5, 15)


def open_identity(stack, path, expected_user):
    path = path.resolve(strict=True)
    settings = client.Configuration()
    settings.debug = False
    settings.retries = 0

    api = stack.enter_context(config.new_client_from_config(
        config_file=str(path),
        context=CONTEXT,
        persist_config=False,
        client_configuration=settings,
    ))
    review = client.AuthenticationV1Api(api).create_self_subject_review(
        client.V1SelfSubjectReview(
            api_version="authentication.k8s.io/v1",
            kind="SelfSubjectReview",
        ),
        _request_timeout=TIMEOUT,
    )
    if review.status.user_info.username != expected_user:
        raise ValueError("Unexpected authenticated service account.")
    return api


def dry_patch(apps, name):
    return apps.patch_namespaced_deployment(
        name,
        NAMESPACE,
        [{"op": "test", "path": "/metadata/name", "value": name}],
        dry_run="All",
        _content_type="application/json-patch+json",
        _request_timeout=TIMEOUT,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collector-kubeconfig", type=Path, required=True)
    parser.add_argument("--executor-kubeconfig", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.output.exists():
        raise SystemExit("Output exists; choose another filename.")

    results = []
    identities = {
        "collector": "system:serviceaccount:boutique:rca-evidence-collector",
        "executor": "system:serviceaccount:boutique:rca-remediation-executor",
    }

    try:
        with ExitStack() as stack:
            collector_api = open_identity(
                stack, args.collector_kubeconfig, identities["collector"]
            )
            executor_api = open_identity(
                stack, args.executor_kubeconfig, identities["executor"]
            )
            collector_core = client.CoreV1Api(collector_api)
            collector_apps = client.AppsV1Api(collector_api)
            executor_core = client.CoreV1Api(executor_api)
            executor_apps = client.AppsV1Api(executor_api)

            cases = [
                (
                    "collector_list_pods", "allowed",
                    lambda: collector_core.list_namespaced_pod(
                        NAMESPACE, limit=1, _request_timeout=TIMEOUT
                    ),
                ),
                (
                    "collector_list_secrets", "http_403",
                    lambda: collector_core.list_namespaced_secret(
                        NAMESPACE, limit=1, _request_timeout=TIMEOUT
                    ),
                ),
                (
                    "collector_patch_target", "http_403",
                    lambda: dry_patch(collector_apps, "productcatalogservice"),
                ),
                (
                    "collector_read_other_namespace", "http_403",
                    lambda: collector_core.list_namespaced_pod(
                        "kube-system", limit=1, _request_timeout=TIMEOUT
                    ),
                ),
                (
                    "executor_read_target", "allowed",
                    lambda: executor_apps.read_namespaced_deployment(
                        "productcatalogservice", NAMESPACE,
                        _request_timeout=TIMEOUT,
                    ),
                ),
                (
                    "executor_dry_patch_target", "allowed",
                    lambda: dry_patch(executor_apps, "productcatalogservice"),
                ),
                (
                    "executor_read_other_deployment", "http_403",
                    lambda: executor_apps.read_namespaced_deployment(
                        "frontend", NAMESPACE, _request_timeout=TIMEOUT
                    ),
                ),
                (
                    "executor_dry_patch_other_deployment", "http_403",
                    lambda: dry_patch(executor_apps, "frontend"),
                ),
                (
                    "executor_list_secrets", "http_403",
                    lambda: executor_core.list_namespaced_secret(
                        NAMESPACE, limit=1, _request_timeout=TIMEOUT
                    ),
                ),
                (
                    "executor_read_other_namespace", "http_403",
                    lambda: executor_apps.read_namespaced_deployment(
                        "productcatalogservice", "default",
                        _request_timeout=TIMEOUT,
                    ),
                ),
            ]

            for name, expected, call in cases:
                details = {}
                try:
                    call()
                    observed = "allowed"
                except ApiException as error:
                    observed = f"http_{error.status}"
                    details["http_status"] = error.status
                except Exception as error:
                    observed = "error"
                    details["error_type"] = type(error).__name__

                results.append({
                    "check": name,
                    "expected": expected,
                    "observed": observed,
                    "passed": observed == expected,
                    **details,
                })

        summary = {
            "recorded_utc": datetime.now(timezone.utc).isoformat(),
            "method": "authenticated_api_requests",
            "context": CONTEXT,
            "verified_identities": identities,
            "persistent_changes_requested": False,
            "source_sha256": hashlib.sha256(
                Path(__file__).read_bytes()
            ).hexdigest(),
            "checks": results,
            "passed": (
                len(results) == 10 and all(r["passed"] for r in results)
            ),
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open(
            "x", encoding="utf-8", newline="\n"
        ) as stream:
            json.dump(summary, stream, indent=2)
            stream.write("\n")

        print(json.dumps({
            "output": str(args.output),
            "checks": len(results),
            "failed": sum(not r["passed"] for r in results),
            "passed": summary["passed"],
        }))
        return 0 if summary["passed"] else 1

    except Exception as error:
        safe = {
            "status": "failed",
            "error_type": type(error).__name__,
        }
        if isinstance(error, ApiException):
            safe["http_status"] = error.status
        print(json.dumps(safe))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
