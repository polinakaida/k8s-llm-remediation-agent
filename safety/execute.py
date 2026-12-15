"""Conditional image restoration with simulated approval and an audit journal."""

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from safety import live_checks, policy
from safety.live_checks import LiveCheckDenied, require, resolve_live
from safety.policy import RestoreImage, evaluate, proposal_sha256


def prepare(data, mode, decision):
    require(mode in ("dry-run", "apply"), "invalid_execution_mode")
    require(decision in ("approve", "deny"), "invalid_simulated_decision")
    result = evaluate(data)
    require(result["static_allowed"], "static_policy_denied")
    proposal = RestoreImage.model_validate(data)
    require(
        mode != "apply" or decision == "approve",
        "simulated_approval_denied",
    )
    return proposal, result


def make_patch(binding):
    index = binding["container_index"]
    require(type(index) is int and index >= 0, "invalid_container_index")
    image_path = f"/spec/template/spec/containers/{index}/image"
    return [
        {
            "op": "test",
            "path": "/metadata/uid",
            "value": binding["deployment_uid"],
        },
        {
            "op": "test",
            "path": "/metadata/resourceVersion",
            "value": binding["deployment_resource_version"],
        },
        {
            "op": "test",
            "path": image_path,
            "value": binding["current_image"],
        },
        {
            "op": "replace",
            "path": image_path,
            "value": binding["replacement_image"],
        },
    ]


def execute(data, core, apps, serialize, *, mode, decision, emit):
    """Use fresh checks; never accept a saved live-check binding."""
    proposal, result = prepare(data, mode, decision)
    approval = {
        "mode": "simulated",
        "decision": decision,
        "proposal_sha256": proposal_sha256(proposal),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    emit(
        "policy_checked",
        policy=result,
        approval=approval,
        proposal=proposal.model_dump(),
        execution_authorised=False,
    )

    binding = resolve_live(proposal, core, apps, serialize)
    emit(
        "live_checks_passed",
        binding=binding,
        execution_authorised=False,
    )
    patch = make_patch(binding)
    kwargs = {
        "_content_type": "application/json-patch+json",
        "_request_timeout": (5, 15),
    }
    if mode == "dry-run":
        kwargs["dry_run"] = "All"

    authorised = mode == "apply" and decision == "approve"

    # The audit event must flush successfully before requesting the patch.
    emit(
        "patch_started",
        patch=patch,
        mode=mode,
        execution_authorised=authorised,
        mutation_possible=authorised,
    )

    updated = serialize(apps.patch_namespaced_deployment(
        proposal.deployment, proposal.namespace, patch, **kwargs
    ))
    meta = updated["metadata"]
    require(
        meta.get("uid") == binding["deployment_uid"],
        "response_identity_mismatch",
    )
    containers = updated["spec"]["template"]["spec"]["containers"]
    require(
        containers[binding["container_index"]].get("image") == proposal.image,
        "response_image_mismatch",
    )

    status = "applied" if authorised else "dry_run_passed"
    emit(
        status,
        execution_authorised=authorised,
        deployment_uid=meta["uid"],
        deployment_resource_version=meta.get("resourceVersion"),
        deployment_generation=meta.get("generation"),
        recovery_verified=False,
    )
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proposal", type=Path, required=True)
    parser.add_argument(
        "--output", type=Path, required=True,
        help="New JSONL audit journal",
    )
    parser.add_argument(
        "--mode", choices=("dry-run", "apply"), default="dry-run"
    )
    parser.add_argument(
        "--simulated-approval",
        choices=("approve", "deny"),
        default="deny",
    )
    args = parser.parse_args(argv)
    args.output.parent.mkdir(parents=True, exist_ok=True)

    try:
        journal = args.output.open("x", encoding="utf-8", newline="\n")
    except FileExistsError:
        raise SystemExit("Journal exists; choose a new evidence filename.")

    state = {"sequence": 0, "mutation_possible": False}
    run_id = str(uuid4())

    with journal:
        def emit(event, **details):
            state["sequence"] += 1
            record = {
                "run_id": run_id,
                "sequence": state["sequence"],
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "event": event,
                **details,
            }
            journal.write(
                json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
            )
            journal.flush()
            os.fsync(journal.fileno())
            if details.get("mutation_possible"):
                state["mutation_possible"] = True

        emit(
            "started",
            mode=args.mode,
            simulated_decision=args.simulated_approval,
            executor_sha256=hashlib.sha256(
                Path(__file__).read_bytes()
            ).hexdigest(),
            policy_sha256=hashlib.sha256(
                Path(policy.__file__).read_bytes()
            ).hexdigest(),
            live_checks_sha256=hashlib.sha256(
                Path(live_checks.__file__).read_bytes()
            ).hexdigest(),
        )

        try:
            raw = args.proposal.read_bytes()
            saved = json.loads(raw.decode("utf-8-sig"))
            require(saved.get("status") == "proposed", "input_has_no_proposal")
            emit(
                "input_read",
                input_sha256=hashlib.sha256(raw).hexdigest(),
            )
            proposal, _ = prepare(
                saved["proposal"], args.mode, args.simulated_approval
            )

            configuration = client.Configuration()
            configuration.retries = 0

            with config.new_client_from_config(
                context=proposal.context,
                persist_config=False,
                client_configuration=configuration,
            ) as api_client:
                status = execute(
                    saved["proposal"],
                    client.CoreV1Api(api_client),
                    client.AppsV1Api(api_client),
                    api_client.sanitize_for_serialization,
                    mode=args.mode,
                    decision=args.simulated_approval,
                    emit=emit,
                )

        except Exception as error:
            uncertain = state["mutation_possible"]
            status = (
                "outcome_unknown" if uncertain
                else "rejected" if isinstance(
                    error, (LiveCheckDenied, ApiException)
                )
                else "error"
            )
            details = {
                "error_type": type(error).__name__,
                "mutation_outcome": "unknown" if uncertain else "not_attempted",
            }
            if isinstance(error, LiveCheckDenied):
                details["reason"] = str(error)
            if isinstance(error, ApiException):
                details["http_status"] = error.status
            emit(status, **details)

    print(json.dumps({
        "output": str(args.output),
        "status": status,
        "recovery_verified": False,
    }))
    return (
        0 if status in ("applied", "dry_run_passed")
        else 2 if status == "rejected"
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
