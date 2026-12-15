"""Operator-controlled image fault for the local lab."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from kubernetes import client, config

CONTEXT = "kind-rca-lab"
NAMESPACE = "boutique"
DEPLOYMENT = "productcatalogservice"
CONTAINER = "server"
EXPECTED = "us-central1-docker.pkg.dev/online-boutique-ci/microservices-demo/productcatalogservice:v0.10.7"
BAD_IMAGE = EXPECTED.rsplit(":", 1)[0] + ":v0.10.7001"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inject", "reset"])
    parser.add_argument("--trial", type=Path, required=True)
    args = parser.parse_args()

    folder = args.trial / "ground-truth"
    original = json.loads(
        (folder / "original-deployment.json").read_text(encoding="utf-8-sig")
    )
    metadata = original["metadata"]
    if metadata["name"] != DEPLOYMENT or metadata["namespace"] != NAMESPACE:
        raise SystemExit("Saved Deployment does not match the fixed lab target.")

    containers = original["spec"]["template"]["spec"]["containers"]
    saved = next(c for c in containers if c["name"] == CONTAINER)
    if saved["image"] != EXPECTED:
        raise SystemExit("Saved image differs from the verified starting image.")

    log_path = folder / "actions.jsonl"
    if args.action == "inject" and log_path.exists():
        raise SystemExit("Use a new trial folder for another injection.")

    target = BAD_IMAGE if args.action == "inject" else saved["image"]
    record = {
        "action_id": str(uuid4()),
        "action": args.action,
        "context": CONTEXT,
        "namespace": NAMESPACE,
        "deployment": DEPLOYMENT,
        "container": CONTAINER,
        "original_image": saved["image"],
        "requested_image": target,
    }

    def log(status):
        record["status"] = status
        record["recorded_utc"] = datetime.now(timezone.utc).isoformat()
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")

    with config.new_client_from_config(
        context=CONTEXT, persist_config=False
    ) as api_client:
        api = client.AppsV1Api(api_client)
        live = api.read_namespaced_deployment(
            DEPLOYMENT, NAMESPACE, _request_timeout=(5, 15)
        )
        if live.metadata.uid != metadata["uid"]:
            raise SystemExit("Deployment identity changed; create a new trial.")
        if live.spec.paused:
            raise SystemExit("Deployment is paused; stop and investigate.")

        index = next(
            i for i, c in enumerate(live.spec.template.spec.containers)
            if c.name == CONTAINER
        )
        current = live.spec.template.spec.containers[index].image
        if current not in (EXPECTED, BAD_IMAGE):
            raise SystemExit("Unexpected live image; refusing to overwrite it.")
        if args.action == "inject" and current != EXPECTED:
            raise SystemExit("The starting image has not been restored.")

        patch = [
            {"op": "test", "path": "/metadata/resourceVersion",
             "value": live.metadata.resource_version},
            {"op": "replace",
             "path": f"/spec/template/spec/containers/{index}/image",
             "value": target},
        ]
        record["previous_image"] = current
        log("started")
        try:
            updated = api.patch_namespaced_deployment(
                DEPLOYMENT, NAMESPACE, patch,
                _content_type="application/json-patch+json",
                _request_timeout=(5, 15),
            )
        except Exception as error:
            record["error_type"] = type(error).__name__
            log("failed")
            raise
        record["deployment_generation"] = updated.metadata.generation
        log("applied")
        print(json.dumps(record))


if __name__ == "__main__":
    main()
