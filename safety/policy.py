"""Static action checks; passing does not authorise Kubernetes execution."""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

POLICY_VERSION = "image-restore-v1"

# Trusted desired state from the versioned Online Boutique source manifest.
# Shared by both participants; never read from trial ground truth.
CATALOGUE = {
    "context": "kind-rca-lab",
    "namespace": "boutique",
    "deployment": "productcatalogservice",
    "container": "server",
    "approved_image": (
        "us-central1-docker.pkg.dev/online-boutique-ci/microservices-demo/"
        "productcatalogservice:v0.10.7"
    ),
}


class RestoreImage(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    action: Literal["restore_approved_image"]
    context: str = Field(min_length=1, max_length=253)
    namespace: str = Field(min_length=1, max_length=63)
    deployment: str = Field(min_length=1, max_length=253)
    container: str = Field(min_length=1, max_length=63)
    image: str = Field(min_length=1, max_length=512)
    expected_current_image: str = Field(min_length=1, max_length=512)
    source_pod: str = Field(min_length=1, max_length=253)
    source_pod_uid: str = Field(min_length=1, max_length=128)


def proposal_sha256(proposal):
    encoded = json.dumps(
        proposal.model_dump(),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def evaluate(proposal_data):
    """Fail closed on schema/allowlist failures; live checks are a later gate."""
    result = {
        "policy_version": POLICY_VERSION,
        "static_allowed": False,
        "execution_authorised": False,
        "approval_required": True,
        "reasons": [],
    }
    try:
        proposal = RestoreImage.model_validate(proposal_data)
    except ValidationError as error:
        result["reasons"] = ["invalid_action_schema"]
        result["schema_errors"] = error.errors(
            include_url=False, include_context=False
        )
        return result

    result["proposal_sha256"] = proposal_sha256(proposal)

    for field in ("context", "namespace", "deployment", "container"):
        if getattr(proposal, field) != CATALOGUE[field]:
            result["reasons"].append(f"{field}_not_allowed")

    if proposal.image != CATALOGUE["approved_image"]:
        result["reasons"].append("image_not_approved")

    if proposal.expected_current_image == proposal.image:
        result["reasons"].append("no_image_change")

    result["static_allowed"] = not result["reasons"]
    return result
