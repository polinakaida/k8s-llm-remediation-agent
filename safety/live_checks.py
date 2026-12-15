"""Read-only live identity checks; never patch, delete or create resources."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from safety.policy import RestoreImage, evaluate, proposal_sha256

TIMEOUT = (5, 15)


class LiveCheckDenied(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise LiveCheckDenied(reason)


def controller(resource, kind):
    owners = [
        r for r in resource["metadata"].get("ownerReferences", [])
        if r.get("controller") is True
    ]
    require(len(owners) == 1, "controller_owner_missing_or_ambiguous")
    owner = owners[0]
    require(
        owner.get("kind") == kind
        and owner.get("apiVersion") == "apps/v1"
        and owner.get("uid")
        and owner.get("name"),
        "controller_owner_invalid",
    )
    return owner


def image_index(containers, name, expected):
    matches = [
        (i, c) for i, c in enumerate(containers)
        if c.get("name") == name
    ]
    require(len(matches) == 1, "container_missing_or_ambiguous")
    index, container = matches[0]
    require(container.get("image") == expected, "current_image_changed")
    return index


def check_identity(resource, name, namespace, uid):
    meta = resource["metadata"]
    require(
        meta.get("name") == name and meta.get("namespace") == namespace,
        "resource_name_or_namespace_mismatch",
    )
    require(
        meta.get("uid") == uid and bool(uid),
        "resource_uid_mismatch",
    )
    require(not meta.get("deletionTimestamp"), "resource_is_terminating")


def resolve_live(proposal, core, apps, serialize):
    """Re-read the controller chain and return a conditional binding."""
    require(
        evaluate(proposal.model_dump())["static_allowed"],
        "static_policy_denied",
    )
    namespace = proposal.namespace

    pod = serialize(core.read_namespaced_pod(
        proposal.source_pod, namespace, _request_timeout=TIMEOUT
    ))
    check_identity(
        pod, proposal.source_pod, namespace, proposal.source_pod_uid
    )
    require(
        pod.get("status", {}).get("phase") in ("Pending", "Running"),
        "pod_is_terminal",
    )
    image_index(
        pod["spec"]["containers"],
        proposal.container,
        proposal.expected_current_image,
    )
    states = [
        c for c in pod.get("status", {}).get("containerStatuses", [])
        if c.get("name") == proposal.container
    ]
    require(
        len(states) == 1
        and states[0].get("state", {}).get("waiting", {}).get("reason")
        in ("ErrImagePull", "ImagePullBackOff"),
        "image_pull_failure_not_active",
    )

    rs_owner = controller(pod, "ReplicaSet")
    replica_set = serialize(apps.read_namespaced_replica_set(
        rs_owner["name"], namespace, _request_timeout=TIMEOUT
    ))
    check_identity(
        replica_set, rs_owner["name"], namespace, rs_owner["uid"]
    )
    image_index(
        replica_set["spec"]["template"]["spec"]["containers"],
        proposal.container,
        proposal.expected_current_image,
    )
    deployment_owner = controller(replica_set, "Deployment")
    require(
        deployment_owner["name"] == proposal.deployment,
        "deployment_owner_mismatch",
    )

    deployment = serialize(apps.read_namespaced_deployment(
        proposal.deployment, namespace, _request_timeout=TIMEOUT
    ))
    check_identity(
        deployment, proposal.deployment,
        namespace, deployment_owner["uid"],
    )
    spec, meta = deployment["spec"], deployment["metadata"]
    require(spec.get("paused") is not True, "deployment_is_paused")

    replicas = spec.get("replicas")
    require(
        type(replicas) is int and replicas > 0,
        "deployment_has_no_desired_replicas",
    )
    require(
        bool(meta.get("resourceVersion")),
        "deployment_resource_version_missing",
    )
    require(
        type(meta.get("generation")) is int,
        "deployment_generation_missing",
    )
    require(
        deployment.get("status", {}).get("observedGeneration", 0)
        >= meta["generation"],
        "deployment_generation_not_observed",
    )
    index = image_index(
        spec["template"]["spec"]["containers"],
        proposal.container,
        proposal.expected_current_image,
    )

    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "proposal_sha256": proposal_sha256(proposal),
        "context": proposal.context,
        "namespace": namespace,
        "pod": proposal.source_pod,
        "pod_uid": proposal.source_pod_uid,
        "replica_set": rs_owner["name"],
        "replica_set_uid": rs_owner["uid"],
        "deployment": proposal.deployment,
        "deployment_uid": meta["uid"],
        "deployment_resource_version": meta["resourceVersion"],
        "deployment_generation": meta["generation"],
        "container_index": index,
        "current_image": proposal.expected_current_image,
        "replacement_image": proposal.image,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proposal", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.output.exists():
        raise SystemExit("Output exists; choose a new evidence filename.")

    record = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "mode": "read_only",
        "execution_authorised": False,
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    phase = "static_policy"

    try:
        raw = args.proposal.read_bytes()
        record["input_sha256"] = hashlib.sha256(raw).hexdigest()
        saved = json.loads(raw.decode("utf-8-sig"))

        require(saved.get("status") == "proposed", "input_has_no_proposal")
        record["policy"] = evaluate(saved["proposal"])
        require(record["policy"]["static_allowed"], "static_policy_denied")
        proposal = RestoreImage.model_validate(saved["proposal"])

        phase = "live_identity"
        with config.new_client_from_config(
            context=proposal.context, persist_config=False
        ) as api_client:
            record["binding"] = resolve_live(
                proposal,
                client.CoreV1Api(api_client),
                client.AppsV1Api(api_client),
                api_client.sanitize_for_serialization,
            )
        record["status"] = "live_checks_passed"

    except ApiException as error:
        record.update(
            status="rejected",
            error={
                "phase": phase,
                "reason": "kubernetes_read_failed",
                "http_status": error.status,
            },
        )
    except LiveCheckDenied as error:
        record.update(
            status="rejected",
            error={"phase": phase, "reason": str(error)},
        )
    except Exception as error:
        record.update(
            status="error",
            error={"phase": phase, "type": type(error).__name__},
        )

    record["completed_at"] = datetime.now(timezone.utc).isoformat()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")

    print(json.dumps({
        "output": str(args.output),
        "status": record["status"],
        "execution_authorised": False,
        "error": record.get("error"),
    }))
    return (
        0 if record["status"] == "live_checks_passed"
        else 2 if record["status"] == "rejected"
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
