"""Strict diagnosis fields and citation checks, not correctness scoring."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Diagnosis(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    category: Literal["image_reference_not_found", "no_matching_fault", "unknown"]
    pod: str | None
    container: str | None
    evidence: list[str] = Field(max_length=4)


def output_schema():
    def strip_titles(value):
        if isinstance(value, dict):
            return {k: strip_titles(v) for k, v in value.items() if k != "title"}
        if isinstance(value, list):
            return [strip_titles(v) for v in value]
        return value
    return strip_titles(Diagnosis.model_json_schema())


def validate_grounding(diagnosis, view):
    if diagnosis.category != "image_reference_not_found":
        if diagnosis.pod is not None or diagnosis.container is not None or diagnosis.evidence:
            raise ValueError("A non-diagnosis must have null targets and no citations.")
        return
    pods = [
        p for p in view["resources"]["pods"]["items"]
        if p["metadata"]["name"] == diagnosis.pod
        and p["metadata"]["namespace"] == view["namespace"]
    ]
    if len(pods) != 1 or not diagnosis.container or not diagnosis.evidence:
        raise ValueError("Diagnosis needs one known Pod, a container and event citations.")
    pod = pods[0]
    paths = [
        f"spec.{kind}{{{c['name']}}}"
        for kind in ("containers", "initContainers")
        for c in pod["spec"].get(kind, [])
        if c["name"] == diagnosis.container
    ]
    if len(paths) != 1 or len(set(diagnosis.evidence)) != len(diagnosis.evidence):
        raise ValueError("Unknown container or duplicate event citations.")
    events = {
        e["metadata"]["name"]: e
        for e in view["resources"]["events"]["items"]
    }
    for name in diagnosis.evidence:
        if name not in events:
            raise ValueError("The model cited an event absent from the input.")
        ref = events[name]["involvedObject"]
        if (
            ref.get("kind") != "Pod"
            or ref.get("uid") != pod["metadata"]["uid"]
            or ref.get("namespace") != view["namespace"]
            or ref.get("fieldPath") not in (None, paths[0])
        ):
            raise ValueError("Cited event does not refer to the selected Pod/container.")
