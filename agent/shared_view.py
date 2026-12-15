"""Build a bounded diagnostic view shared by baseline and model diagnosis."""

import argparse
import hashlib
import json
from pathlib import Path

MESSAGE_CHARS = 240


def canonical_bytes(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def pick(value, names):
    return {name: value[name] for name in names if name in value}


def needs_attention(pod):
    status = pod.get("status", {})
    if pod["metadata"].get("deletionTimestamp") or status.get("phase") == "Succeeded":
        return False
    ready = any(
        c.get("type") == "Ready" and c.get("status") == "True"
        for c in status.get("conditions", [])
    )
    return (
        status.get("phase") != "Running" or not ready
        or any(c.get("ready") is not True for c in status.get("containerStatuses", []))
    )


def compact_pod(pod):
    meta = pick(pod["metadata"], ("name", "namespace", "uid", "labels"))
    meta["ownerReferences"] = [
        pick(r, ("name", "kind", "controller"))
        for r in pod["metadata"].get("ownerReferences", [])
    ]
    spec, status = {}, pick(pod.get("status", {}), ("phase",))
    for spec_key, status_key in (
        ("containers", "containerStatuses"),
        ("initContainers", "initContainerStatuses"),
    ):
        spec[spec_key] = [
            pick(c, ("name", "image"))
            for c in pod.get("spec", {}).get(spec_key, [])
        ]
        status[status_key] = []
        for container in pod.get("status", {}).get(status_key, []):
            entry = pick(container, ("name", "ready", "restartCount"))
            entry["state"] = {
                kind: pick(state, ("reason", "exitCode"))
                for kind, state in container.get("state", {}).items()
            }
            status[status_key].append(entry)
    return {"metadata": meta, "spec": spec, "status": status}


def build_view(snapshot, max_bytes=2600):
    if snapshot.get("schema_version") != "1.0":
        raise ValueError("Expected collector evidence schema 1.0.")
    resources = snapshot["resources"]
    for kind in ("pods", "events"):
        if resources.get(kind, {}).get("status") != "ok":
            raise ValueError(f"Cannot prepare shared input: {kind} collection is incomplete.")
    source_pods = resources["pods"]["items"]
    focus = sorted(
        [p for p in source_pods if needs_attention(p)],
        key=lambda p: p["metadata"]["name"],
    )
    uids = {p["metadata"]["uid"] for p in focus}
    source_events = resources["events"]["items"]
    events = []
    for event in sorted(source_events, key=lambda e: e["metadata"]["name"]):
        if event.get("type") != "Warning" or event.get("involvedObject", {}).get("uid") not in uids:
            continue
        message = event.get("message", "")
        events.append({
            "metadata": pick(event["metadata"], ("name",)),
            "involvedObject": pick(
                event["involvedObject"], ("kind", "namespace", "uid", "fieldPath")
            ),
            "reason": event.get("reason"),
            "message": message[:MESSAGE_CHARS],
            "message_truncated": len(message) > MESSAGE_CHARS,
        })
    source_deployments = resources.get("deployments", {})
    deployments = []
    for deployment in source_deployments.get("items", []):
        selector = deployment.get("spec", {}).get("selector", {})
        required = selector.get("matchLabels", {})
        if not required or selector.get("matchExpressions"):
            continue
        if any(
            p["metadata"].get("namespace") == deployment["metadata"].get("namespace")
            and all(p["metadata"].get("labels", {}).get(k) == v for k, v in required.items())
            for p in focus
        ):
            deployments.append({
                "metadata": pick(deployment["metadata"], ("name", "namespace")),
                "spec": pick(deployment["spec"], ("selector", "replicas")),
                "status": pick(
                    deployment.get("status", {}),
                    ("replicas", "readyReplicas", "updatedReplicas", "availableReplicas"),
                ),
            })
    view = {
        "schema_version": "1.0",
        "view_policy": "nonready_pods_warning_events_v1",
        "capture_id": snapshot["capture_id"],
        "context": snapshot["context"],
        "namespace": snapshot["namespace"],
        "observed_at": snapshot["completed_at"],
        "complete": False,
        "omitted": [
            "other_pods", "unrelated_deployments", "normal_or_unrelated_events",
            "services", "endpoint_slices", "logs", "metrics", "unused_fields",
        ],
        "source_counts": {
            kind: len(resources.get(kind, {}).get("items", []))
            for kind in ("pods", "deployments", "events")
        },
        "resources": {
            "pods": {"status": "ok", "items": [compact_pod(p) for p in focus]},
            "events": {"status": "ok", "items": events},
            "deployments": {
                "status": source_deployments.get("status", "error"),
                "items": sorted(deployments, key=lambda d: d["metadata"]["name"]),
            },
        },
    }
    if len(canonical_bytes(view)) > max_bytes:
        raise ValueError("Shared view exceeds the byte budget; no further data was silently removed.")
    return view


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-bytes", type=int, default=2600)
    args = parser.parse_args()
    audit_path = args.output.with_suffix(".audit.json")
    if args.output.exists() or audit_path.exists():
        raise SystemExit("Output or audit already exists; choose a new evidence path.")
    raw = args.input.read_bytes()
    snapshot = json.loads(raw.decode("utf-8-sig"))
    view = build_view(snapshot, max_bytes=args.max_bytes)
    encoded = canonical_bytes(view)
    file_bytes = encoded + b"\n"
    audit = {
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "canonical_source_sha256": hashlib.sha256(canonical_bytes(snapshot)).hexdigest(),
        "canonical_view_sha256": hashlib.sha256(encoded).hexdigest(),
        "view_file_sha256": hashlib.sha256(file_bytes).hexdigest(),
        "builder_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "source_collection_complete": snapshot["complete"],
        "view_bytes": len(encoded),
        "max_bytes": args.max_bytes,
        "event_message_limit_chars": MESSAGE_CHARS,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as stream:
        stream.write(file_bytes)
    with audit_path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(audit, stream, indent=2)
        stream.write("\n")
    print(json.dumps({
        "output": str(args.output), "view_bytes": len(encoded),
        "pods": len(view["resources"]["pods"]["items"]),
        "events": len(view["resources"]["events"]["items"]),
    }))


if __name__ == "__main__":
    main()
