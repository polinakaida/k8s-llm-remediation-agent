"""Capture bounded, read-only Kubernetes evidence from an explicit context."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import kubernetes
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
from urllib3.exceptions import HTTPError


TIMEOUT = (5, 15)  # Connection timeout and read timeout, in seconds.
RESOURCE_LIMIT = 200
LOG_BYTE_LIMIT = 8192
READ_ERRORS = (ApiException, HTTPError, OSError)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def source_revision():
    """Identify the actual collector source, including uncommitted changes."""
    root = Path(__file__).resolve().parents[1]
    result = {"file_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True,
            text=True, timeout=5, check=False,
        )
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True,
            text=True, timeout=5, check=False,
        )
        result["git_commit"] = revision.stdout.strip() if revision.returncode == 0 else None
        result["working_tree_dirty"] = bool(status.stdout) if status.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        result.update(git_commit=None, working_tree_dirty=None)
    return result


def error_details(error):
    # Avoid dumping API headers, response bodies or client configuration.
    return {
        "type": type(error).__name__,
        "http_status": getattr(error, "status", None),
        "message": str(error.reason if isinstance(error, ApiException) else error)[:300],
    }


def compact_resource(api_client, resource):
    """Keep API field names, spec and status; remove bulky metadata history."""
    data = api_client.sanitize_for_serialization(resource)
    metadata = data.get("metadata", {})
    data["metadata"] = {
        key: metadata[key]
        for key in (
            "name", "namespace", "uid", "resourceVersion", "creationTimestamp",
            "deletionTimestamp", "labels", "ownerReferences",
        )
        if key in metadata
    }
    return data


def collect(api_client, *, context, namespace, tail_lines=100, since_seconds=600):
    """Return evidence, preserving unavailable data as explicit errors."""
    started_at = utc_now()
    core = client.CoreV1Api(api_client)
    apps = client.AppsV1Api(api_client)
    discovery = client.DiscoveryV1Api(api_client)
    evidence = {
        "schema_version": "1.0",
        "capture_id": str(uuid4()),
        "started_at": started_at,
        "context": context,
        "namespace": namespace,
        "collector": {
            "python_version": platform.python_version(),
            "kubernetes_client_version": kubernetes.__version__,
            "source": source_revision(),
        },
        "limits": {
            "resources_per_kind": RESOURCE_LIMIT,
            "log_tail_lines": tail_lines,
            "log_since_seconds": since_seconds,
            "log_bytes_per_stream": LOG_BYTE_LIMIT,
            "request_timeout_seconds": list(TIMEOUT),
        },
        "resources": {},
        "logs": [],
        "metrics": {"status": "not_collected", "reason": "Metrics integration is not implemented yet."},
    }
    readers = {
        "pods": core.list_namespaced_pod,
        "deployments": apps.list_namespaced_deployment,
        "services": core.list_namespaced_service,
        "endpoint_slices": discovery.list_namespaced_endpoint_slice,
        "events": core.list_namespaced_event,
    }
    for kind, read in readers.items():
        section = {"started_at": utc_now()}
        try:
            response = read(namespace, limit=RESOURCE_LIMIT, _request_timeout=TIMEOUT)
            items = response.items or []
            truncated = bool(response.metadata and response.metadata._continue) or len(items) > RESOURCE_LIMIT
            section.update(
                status="truncated" if truncated else "ok",
                resource_version=getattr(response.metadata, "resource_version", None),
                items=sorted(
                    [compact_resource(api_client, item) for item in items[:RESOURCE_LIMIT]],
                    key=lambda item: item["metadata"].get("name", ""),
                ),
            )
        except READ_ERRORS as error:
            section.update(status="error", items=[], error=error_details(error))
        section["completed_at"] = utc_now()
        evidence["resources"][kind] = section

    for pod in evidence["resources"]["pods"]["items"]:
        pod_name = pod["metadata"]["name"]
        for spec_key, status_key in (
            ("containers", "containerStatuses"),
            ("initContainers", "initContainerStatuses"),
        ):
            statuses = {s["name"]: s for s in pod.get("status", {}).get(status_key, [])}
            for container in pod.get("spec", {}).get(spec_key, []):
                name = container["name"]
                restarted = statuses.get(name, {}).get("restartCount", 0) > 0
                for previous in ([False, True] if restarted else [False]):
                    entry = {
                        "pod": pod_name,
                        "pod_uid": pod["metadata"].get("uid"),
                        "container": name,
                        "container_kind": "init" if spec_key == "initContainers" else "application",
                        "previous": previous,
                        "started_at": utc_now(),
                    }
                    try:
                        text = core.read_namespaced_pod_log(
                            pod_name, namespace, container=name, previous=previous,
                            tail_lines=tail_lines, since_seconds=since_seconds,
                            limit_bytes=LOG_BYTE_LIMIT, timestamps=True,
                            _request_timeout=TIMEOUT,
                        )
                        raw = text.encode("utf-8")
                        bounded_text = raw[:LOG_BYTE_LIMIT].decode("utf-8", errors="ignore")
                        lines = bounded_text.splitlines(keepends=True)
                        entry.update(
                            status="ok", text="".join(lines[-tail_lines:]),
                            at_limit=len(raw) >= LOG_BYTE_LIMIT or len(lines) >= tail_lines,
                        )
                    except READ_ERRORS as error:
                        entry.update(status="error", text=None, error=error_details(error))
                    entry["completed_at"] = utc_now()
                    evidence["logs"].append(entry)

    evidence["complete"] = (
        all(section["status"] == "ok" for section in evidence["resources"].values())
        and all(entry["status"] == "ok" for entry in evidence["logs"])
    )
    evidence["completed_at"] = utc_now()
    return evidence


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def write_evidence(path, evidence):
    path.parent.mkdir(parents=True, exist_ok=True)
    # An existing experiment snapshot must never be overwritten.
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(evidence, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Explicit kubeconfig context; no current-context fallback.")
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--output", required=True, type=Path, help="New JSON snapshot file; existing files are refused.")
    parser.add_argument("--tail-lines", type=positive_int, default=100)
    parser.add_argument("--since-seconds", type=positive_int, default=600)
    args = parser.parse_args(argv)
    if args.output.exists():
        print(f"Refusing to overwrite existing evidence: {args.output}", file=sys.stderr)
        return 1
    try:
        with config.new_client_from_config(context=args.context, persist_config=False) as api_client:
            evidence = collect(
                api_client, context=args.context, namespace=args.namespace,
                tail_lines=args.tail_lines, since_seconds=args.since_seconds,
            )
        write_evidence(args.output, evidence)
    except (ConfigException, *READ_ERRORS, ValueError) as error:
        print(f"Collection failed: {error_details(error)['message']}", file=sys.stderr)
        return 1
    counts = {kind: len(section["items"]) for kind, section in evidence["resources"].items()}
    print(json.dumps({"output": str(args.output), "complete": evidence["complete"], "counts": counts, "log_streams": len(evidence["logs"])}))
    return 0 if evidence["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
