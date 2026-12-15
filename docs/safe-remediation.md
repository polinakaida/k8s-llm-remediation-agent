# Safe remediation prototype

## Implemented
- One typed action: restore_approved_image.
- Approved scope: kind-rca-lab / boutique / productcatalogservice / server.
- Replacement image comes from the versioned application configuration, not trial ground truth.
- The baseline selects the eligible candidate directly.
- Each model selects the same constrained candidate or abstains.
- Strict schemas reject extra fields, arbitrary actions and model-supplied approval.
- Static policy checks enforce scope, approved image and an actual image change.
- Read-only live checks verify Pod, ReplicaSet and Deployment ownership by UID.
- Live checks also verify current images, active pull failure and Deployment state.
- Successful live checks record the Deployment resourceVersion for later concurrency protection.

## Validation
- 78 Windows unit tests passed.
- Baseline replay: abstained before, proposed during, abstained after the fault.
- Both Qwen3 models selected restore_approved_image for the archived fault.
- The archived proposal was rejected by live validation with HTTP 404 because its Pod had been deleted.
- Evidence: evidence/14-safe-remediation-20261215T153848Z.

## Current limits
- Executor supports server-side dry-run and explicitly approved simulated execution.
- Deployment attribution during proposal generation is inferred; live validation checks the actual ownership chain.
- The prototype currently supports one workload and one fault family.
- Live end-to-end validation, automated recovery verification and dedicated RBAC remain outstanding.
