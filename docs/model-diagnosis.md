# Shared model diagnosis

## Input
- Baseline and models consume the same versioned compact diagnostic views.
- SHA256 checks confirmed identical view files across the development cases.
- Initial policy: non-ready Pods, related Deployments and Warning events.
- Views are limited to 2600 bytes; event messages to 240 characters.
- Exclusions and message truncation are explicit.
- Logs, metrics, services and other excluded information remain in the original captures.
- This policy supports the initial image-pull scenario; broader fault coverage requires extension.

## Output checks
- Pydantic 2.13.4 validates types and rejects extra fields.
- Citation checks verify event identity, Pod UID, namespace and container references within the snapshot.
- These checks do not establish cause correctness or authorise Kubernetes changes.
- Raw records retain diagnosis_correct=null and scoring_status=not_scored.
- Requests, responses, errors, source hashes and timing observations are retained.

## Development results
- Initial 8B attempt identified the expected cause and target but cited message text instead of event IDs.
- Grounding validation rejected that response; the original result remains preserved.
- Prompt contract V2 explicitly requires event metadata.name values.
- Both models used V2 for the paired before/fault/after checks.
- Their V2 predictions matched the known image-pull case and its controls.
- All 48 tests passed on Windows.

## Evidence
- evidence/12-shared-input-20261215T143756Z
- evidence/13-model-diagnosis-20261215T145934Z

## Remaining scope
Typed action proposals, independent action-policy enforcement and automated remediation remain planned.
Formal repeated evaluation and controlled performance measurements remain planned.
