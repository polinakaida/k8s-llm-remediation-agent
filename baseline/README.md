# Rule-based diagnostic baseline

Version: 0.1.0

## Current rule
- Identifies an image reference reported as not found by the registry.
- Requires a currently failing application or init container.
- Matches events by Pod UID, namespace, container and exact quoted image.
- Ignores terminating Pods and historical events without a current failure.
- Abstains when an image pull failure lacks supporting NotFound evidence.
- Uses only the supplied diagnostic snapshot; no injection records are read.

## Output
- Reports the affected Pod, container, image and supporting events.
- Deployment candidates are inferred from selectors and ReplicaSet names.
- Full ownership verification is required before using a candidate for execution.
- no_matching_rule is not a general health assessment.
- Partial captures remain usable when the required Pod and Event reads succeeded.
- Records input/source hashes, timestamps and diagnostic processing time.
- Existing result files are not overwritten.

## Validation
- Combined collector and baseline suite: 21 passing Windows tests.
- Saved before/fault/after captures produced 0/1/0 findings.
- Regression cases cover wrong UIDs, authentication errors, unrelated containers, image prefixes and ambiguous mappings.

## Current scope
One diagnostic rule is implemented. Action proposals and automated remediation remain planned.
