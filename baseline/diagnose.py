"""Diagnose an unresolved image reference from collector evidence only."""

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter_ns

RULE = "image-reference-not-found-v1"
PULL_ERRORS = {"ErrImagePull", "ImagePullBackOff"}
NOT_FOUND = re.compile(r"\bnot\s*found\b|\bmanifest[ _-]unknown\b", re.I)


def deployment_candidate(pod, deployments):
    """Infer a candidate; full ReplicaSet ownership verification comes later."""
    meta = pod["metadata"]
    labels = meta.get("labels", {})
    owners = [r["name"] for r in meta.get("ownerReferences", [])
              if r.get("kind") == "ReplicaSet" and r.get("controller")]
    candidates = []
    for deployment in deployments:
        target = deployment["metadata"]
        selector = deployment.get("spec", {}).get("selector", {})
        required = selector.get("matchLabels", {})
        if target.get("namespace") != meta.get("namespace"):
            continue
        if not required or selector.get("matchExpressions"):
            continue
        if all(labels.get(k) == v for k, v in required.items()) and any(
            owner.startswith(target["name"] + "-") for owner in owners
        ):
            candidates.append(target["name"])
    return candidates[0] if len(candidates) == 1 else None


def diagnose(snapshot):
    if snapshot.get("schema_version") != "1.0":
        raise ValueError("Expected collector evidence schema 1.0.")
    resources = snapshot.get("resources", {})
    issues = [kind for kind in ("pods", "events")
              if resources.get(kind, {}).get("status") != "ok"]
    result = {
        "baseline_version": "0.1.0", "capture_id": snapshot.get("capture_id"),
        "context": snapshot.get("context"), "namespace": snapshot.get("namespace"),
        "input_collection_complete": snapshot.get("complete"),
        "critical_evidence_issues": issues, "findings": [], "abstentions": [],
    }
    if issues:
        result["status"] = "insufficient_evidence"
        return result
    deployments = resources.get("deployments", {})
    candidates = deployments.get("items", []) if deployments.get("status") == "ok" else []
    events = resources["events"]["items"]
    for pod in resources["pods"]["items"]:
        meta = pod["metadata"]
        if meta.get("deletionTimestamp") or pod.get("status", {}).get("phase") in ("Succeeded", "Failed"):
            continue
        for spec_key, status_key in (("containers", "containerStatuses"),
                                     ("initContainers", "initContainerStatuses")):
            images = {c["name"]: c["image"] for c in pod.get("spec", {}).get(spec_key, [])}
            for container in pod.get("status", {}).get(status_key, []):
                reason = container.get("state", {}).get("waiting", {}).get("reason")
                if reason not in PULL_ERRORS:
                    continue
                image = images.get(container["name"])
                matches = []
                for event in events:
                    ref = event.get("involvedObject", {})
                    message = event.get("message", "")
                    if (meta.get("uid") and ref.get("uid") == meta["uid"]
                            and ref.get("kind") == "Pod"
                            and ref.get("namespace") == meta.get("namespace")
                            and ref.get("fieldPath") in (None, f"spec.{spec_key}{{{container['name']}}}")
                            and event.get("reason") == "Failed" and image and f'"{image}"' in message
                            and "failed to pull" in message.lower() and NOT_FOUND.search(message)):
                        matches.append({"event": event["metadata"]["name"], "message": message})
                if matches:
                    result["findings"].append({
                        "rule_id": RULE, "category": "image_reference_not_found",
                        "namespace": meta.get("namespace"), "pod": meta["name"],
                        "pod_uid": meta["uid"], "container": container["name"], "image": image,
                        "deployment_candidate": deployment_candidate(pod, candidates),
                        "deployment_mapping": "inferred_from_selector_and_replicaset_name",
                        "evidence": {"waiting_reason": reason, "events": matches},
                    })
                else:
                    result["abstentions"].append({
                        "pod": meta["name"], "container": container["name"],
                        "reason": "Image pull is failing, but registry NotFound is not established.",
                    })
    result["status"] = ("diagnosed" if result["findings"] else
                        "abstained" if result["abstentions"] else "no_matching_rule")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    snapshot = json.loads(raw.decode("utf-8-sig"))
    started = perf_counter_ns()
    result = diagnose(snapshot)
    result["diagnosis_latency_ms"] = round((perf_counter_ns() - started) / 1_000_000, 3)
    result["recorded_utc"] = datetime.now(timezone.utc).isoformat()
    result["input_sha256"] = hashlib.sha256(raw).hexdigest()
    result["source_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "status": result["status"],
                      "findings": len(result["findings"]), "abstentions": len(result["abstentions"])}))


if __name__ == "__main__":
    main()
