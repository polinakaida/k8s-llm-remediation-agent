"""Verify a lab repair using saved state, its execution journal and HTTP."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

APPROVED_IMAGE = (
    "us-central1-docker.pkg.dev/online-boutique-ci/microservices-demo/"
    "productcatalogservice:v0.10.7"
)


def probe_homepage():
    try:
        with build_opener(ProxyHandler({})).open(
            "http://127.0.0.1:8080/", timeout=30
        ) as reply:
            body = reply.read(1024 * 1024 + 1)
            return {
                "status": reply.status,
                "contains_store_name": b"Online Boutique" in body,
                "within_byte_limit": len(body) <= 1024 * 1024,
            }
    except HTTPError as error:
        return {
            "status": error.code,
            "contains_store_name": False,
            "within_byte_limit": True,
        }
    except Exception as error:
        return {
            "status": None,
            "contains_store_name": False,
            "within_byte_limit": False,
            "error_type": type(error).__name__,
        }


def assess(after, original, proposal_record, journal, http, proposal_file_sha256):
    resources = after["resources"]
    deployments = [
        d for d in resources["deployments"]["items"]
        if d["metadata"].get("name") == "productcatalogservice"
        and d["metadata"].get("namespace") == "boutique"
    ]
    if len(deployments) != 1:
        raise ValueError("Expected one target Deployment.")

    deployment = deployments[0]
    applied_events = [e for e in journal if e.get("event") == "applied"]
    applied = applied_events[-1] if applied_events else {}
    inputs = [e for e in journal if e.get("event") == "input_read"]
    desired = deployment["spec"].get("replicas")
    status = deployment.get("status", {})
    servers = [
        c for c in deployment["spec"]["template"]["spec"]["containers"]
        if c.get("name") == "server"
    ]
    pods = resources["pods"]["items"]
    targets = [
        p for p in pods
        if p["metadata"].get("labels", {}).get("app") == "productcatalogservice"
        and p["metadata"].get("namespace") == "boutique"
    ]

    targets_ready = bool(targets) and all(
        p.get("status", {}).get("phase") == "Running"
        and not p["metadata"].get("deletionTimestamp")
        and any(
            c.get("type") == "Ready" and c.get("status") == "True"
            for c in p.get("status", {}).get("conditions", [])
        )
        and len([
            c for c in p["spec"]["containers"]
            if c.get("name") == "server" and c.get("image") == APPROVED_IMAGE
        ]) == 1
        for p in targets
    )

    try:
        snapshot_later = (
            datetime.fromisoformat(after["completed_at"])
            >= datetime.fromisoformat(applied["recorded_at"])
        )
    except (KeyError, TypeError, ValueError):
        snapshot_later = False

    generation = applied.get("deployment_generation")
    positive_desired = type(desired) is int and desired > 0

    return {
        "after_capture_complete": (
            after.get("complete") is True
            and all(
                resources[k].get("status") == "ok"
                for k in ("pods", "deployments")
            )
        ),
        "correct_context": after.get("context") == "kind-rca-lab",
        "correct_namespace": after.get("namespace") == "boutique",
        "one_confirmed_apply_event": (
            len(applied_events) == 1
            and applied.get("execution_authorised") is True
            and bool(journal)
            and journal[-1].get("event") == "applied"
        ),
        "same_deployment_uid": (
            bool(original["metadata"].get("uid"))
            and deployment["metadata"].get("uid") == original["metadata"]["uid"]
        ),
        "deployment_uid_matches_execution": (
            bool(applied.get("deployment_uid"))
            and deployment["metadata"].get("uid") == applied["deployment_uid"]
        ),
        "approved_image_restored": (
            len(servers) == 1 and servers[0].get("image") == APPROVED_IMAGE
        ),
        "applied_generation_observed": (
            type(generation) is int and generation > 0
            and status.get("observedGeneration", 0) >= generation
        ),
        "desired_replicas_positive": positive_desired,
        "updated_replicas_match": (
            positive_desired and status.get("updatedReplicas") == desired
        ),
        "ready_replicas_match": (
            positive_desired and status.get("readyReplicas") == desired
        ),
        "available_replicas_match": (
            positive_desired and status.get("availableReplicas") == desired
        ),
        "target_pods_ready_on_approved_image": targets_ready,
        "failed_pod_removed": (
            bool(proposal_record["proposal"].get("source_pod_uid"))
            and not any(
                p["metadata"].get("uid")
                == proposal_record["proposal"]["source_pod_uid"]
                for p in pods
            )
        ),
        "snapshot_taken_after_apply": snapshot_later,
        "homepage_http_200": http.get("status") == 200,
        "homepage_contains_store_name": (
            http.get("contains_store_name") is True
            and http.get("within_byte_limit") is True
        ),
        "execution_input_hash_matches": (
            len(inputs) == 1
            and inputs[0].get("input_sha256") == proposal_file_sha256
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", type=Path, required=True)
    parser.add_argument(
        "--label", choices=("baseline", "8b", "14b"), required=True
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.output.exists():
        raise SystemExit("Verification exists; choose another filename.")

    record = {
        "recorded_utc": datetime.now(timezone.utc).isoformat(),
        "scenario": "blocked_deployment_rollout",
        "passed": False,
        "verifier_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }

    try:
        paths = {
            "after_snapshot": args.trial / "diagnostic/after.json",
            "original_deployment": (
                args.trial / "ground-truth/original-deployment.json"
            ),
            "proposal": args.trial / f"runs/fault-{args.label}-proposal.json",
            "execution_journal": args.trial / f"runs/{args.label}-apply.jsonl",
        }
        raw = {key: path.read_bytes() for key, path in paths.items()}
        record["input_sha256"] = {
            key: hashlib.sha256(value).hexdigest()
            for key, value in raw.items()
        }
        data = {
            key: json.loads(value.decode("utf-8-sig"))
            for key, value in raw.items()
            if key != "execution_journal"
        }
        journal = [
            json.loads(line)
            for line in raw["execution_journal"].decode("utf-8-sig").splitlines()
            if line.strip()
        ]
        expected = (
            "baseline" if args.label == "baseline"
            else f"qwen3:{args.label}-q4_K_M"
        )
        if data["proposal"].get("participant") != expected:
            raise ValueError("Proposal participant does not match label.")

        record["executed_participant"] = expected
        record["http"] = probe_homepage()
        record["checks"] = assess(
            data["after_snapshot"],
            data["original_deployment"],
            data["proposal"],
            journal,
            record["http"],
            record["input_sha256"]["proposal"],
        )
        record["passed"] = all(record["checks"].values())

    except Exception as error:
        record["error_type"] = type(error).__name__

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")

    print(json.dumps({
        "output": str(args.output),
        "checks": len(record.get("checks", {})),
        "passed": record["passed"],
        "error_type": record.get("error_type"),
    }))
    return 0 if record["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
