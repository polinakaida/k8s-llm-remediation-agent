
## 2026-12-13 18:30:49 UTC — Local cluster setup

- Implemented: a single-node kind cluster named rca-lab.
- Reproducibility: Kubernetes v1.36.4 pinned by image digest in cluster/kind-config.yaml.
- Decision: begin with one node for the initial prototype within the shared memory budget.
- Validation: node Ready; Kubernetes system Pods Running with zero restarts in the initial verification.
- Evidence snapshot: evidence/01-cluster-20261213T183049Z
- Reproduction command: kind create cluster --config cluster/kind-config.yaml --wait 180s
- Current scope: infrastructure setup verified; application deployment and agent implementation remain outstanding.
- Next milestone: deploy a version-pinned Online Boutique application and verify application health.


## 2026-12-13T18:45:34Z - Online Boutique deployment

- Deployed Online Boutique v0.10.7 into boutique on kind-rca-lab.
- Recorded upstream commit, manifest SHA256 and licence.
- Added Kustomize configuration and deployment instructions.
- Initial snapshot: 12 available Deployments; 12 Ready Pods; zero restarts.
- Automated homepage check: HTTP 200 and expected store name present.
- User-reported manual check: browsing and adding a product to the cart succeeded.
- Evidence: evidence/02-boutique-20261213T184534Z
- Outstanding: checkout verification, Redis image pinning and fault recovery.

## 2026-12-13T19:06:53.1229984Z - Checkout verification and Redis pin

- Recorded user-reported successful checkout and an empty cart afterwards.
- Saved the confirmation screenshot and its SHA256 in checkout-check.json.
- Replaced the floating Redis tag in the local overlay with its observed runtime digest.
- Redis rollout completed successfully.
- Post-change evidence: evidence/03-redis-pin-20261213T190639Z
- Online Boutique service images still use release tags; runtime digests are recorded.

## 2026-12-13 - Python evidence collector implementation

- Added a namespace-scoped collector using Kubernetes Python client 36.0.3.
- Requires an explicit context and namespace; does not persist kubeconfig changes.
- Captures Pods, Deployments, Services, EndpointSlices, retained Events and bounded current/init/previous logs.
- Preserves missing reads and truncation as explicit partial evidence; refuses to overwrite existing snapshots.
- Records collection intervals, limits, source identity and runtime versions.
- Validation: 10 offline tests passed on Linux/Python 3.12.16, including forbidden API reads, missing previous logs, oversized logs and snapshot preservation; pip check passed.
- Offline validation evidence: evidence/04-collector-development-20261213
- Windows setup separately reported Python 3.14.10 and client 36.0.3 with pip check passing; running the collector against that cluster remains pending.
- Metrics, dedicated read-only RBAC, diagnosis and remediation are not implemented in this milestone.

## 2026-12-13T19:31:31.175209+00:00 - Windows collector validation

- All 10 unit tests passed on Windows, as recorded in the terminal output.
- Runtime: Python 3.14.10; Kubernetes client 36.0.3.
- Live collection completed successfully with exit code 0.
- Captured 12 Pods, 12 Deployments, 12 Services, 12 EndpointSlices, 109 Events and 13 log streams.
- Saved installed dependency versions alongside the capture.
- Evidence: evidence/05-healthy-20261213T193130Z
- Collection completeness describes successful reads, not application health.
- Metrics, dedicated read-only RBAC, diagnosis and remediation remain outstanding.

## 2026-12-13T19:58:27.2822552Z - First image-pull fault and reset

- Added reusable Python injection and reset controls for the fixed lab target.
- Confirmed nonexistent image tag through registry NotFound events.
- Observed ErrImagePull and ImagePullBackOff on the replacement Pod.
- Saved complete before/after captures and partial fault evidence with unavailable logs.
- Restored the original image and confirmed rollout completion.
- All eight independent post-reset verification checks passed.
- Original Pod was Ready in the fault snapshot; HTTP availability during the fault was not measured.
- Trial evidence: evidence/06-image-pull-20261213T194810Z
- This was an operator-controlled trial; automated diagnosis and agent safety enforcement remain outstanding.

## 2026-12-13T20:55:56.0944066Z - Planned model installation

- Installed qwen3:8b-q4_K_M and qwen3:14b-q4_K_M.
- Removed the previously installed qwen3.5:9b model.
- Ollama CLI version: 0.40.21.
- Model storage: D:\Ollama\Models.
- Saved model manifest digests, quantisation details, version and storage paths.
- Evidence: evidence/07-model-download-20261213T205158Z
- Inference, GPU residency, context limits and latency testing remain planned.

## 2026-12-15T13:58:51.5450272Z - First diagnostic baseline

- Implemented an evidence-only rule for registry image-reference failures.
- Before/fault/after captures produced 0/1/0 findings.
- Identified the affected Pod, server container and unresolved image reference.
- Deployment attribution is an inferred candidate, pending full ownership verification.
- All 21 collector and baseline tests passed on Windows.
- Evidence: evidence/08-baseline-20261215T135427Z
- Action proposals, policy validation and automated execution remain outstanding.

## 2026-12-15T14:23:19.4218846Z - Local Ollama client validation

- Added reusable Python JSON transport and a reproducible smoke-test runner.
- All 31 collector, baseline and client tests passed on Windows.
- Both Qwen3 Q4_K_M models returned valid, correct smoke-test JSON.
- Both models showed 100% GPU placement at context 4096.
- The Python client passed an additional live check using the 14B model.
- Saved requests, responses, validation results, runtime placement and timing observations.
- Evidence: evidence/09-ollama-smoke-20261215T140321Z
- Evidence: evidence/10-ollama14b-smoke-20261215T141031Z
- Evidence: evidence/11-ollama-client-20261215T141649Z
- Kubernetes diagnosis and action-policy enforcement remain outstanding.

## 2026-12-15T15:28:57.8294710Z - Shared-input model diagnosis

- Prepared bounded diagnostic views with explicit omissions and audit hashes.
- Confirmed baseline and both models read identical view files.
- Preserved the initial 8B citation-grounding failure.
- Clarified the event-ID contract in prompt V2 without weakening validation.
- Both models matched the known fault and before/after controls under V2.
- All 48 tests passed on Windows.
- Evidence: evidence/12-shared-input-20261215T143756Z
- Evidence: evidence/13-model-diagnosis-20261215T145934Z
- These were development checks covering one fault family.
- Action proposals, policy enforcement and automated remediation remain outstanding.

## 2026-12-15T15:57:13.7843533Z - Typed proposals and live safety validation

- Added a constrained image-restore catalogue shared by baseline and model action selection.
- Added strict proposal schemas and independent static scope/image checks.
- Baseline abstained on before/after controls and proposed restoration for the fault.
- Both local Qwen3 models selected the eligible restore action.
- Added read-only verification of live Pod-to-ReplicaSet-to-Deployment ownership by UID.
- Archived proposal was rejected with HTTP 404 because its source Pod no longer existed.
- All 78 Windows unit tests passed.
- Evidence: evidence/14-safe-remediation-20261215T153848Z.
- Approval, execution and automated recovery verification remain outstanding.

## 2026-12-15T16:06:08.3495425Z - Conditional executor implementation

- Added server-side dry-run and explicitly approved simulated execution.
- Executor repeats live ownership checks before constructing its patch.
- Patch tests Deployment UID, resourceVersion and current image before replacement.
- Audit events are flushed before the patch request; client retries are disabled.
- Simulated denial was rejected before client creation; mutation was not attempted.
- All 90 Windows unit tests passed.
- Evidence: evidence/15-executor-20261215T160054Z.
- Live end-to-end repair and independent recovery verification remain outstanding.
- Prototype currently uses the operator kubeconfig; dedicated RBAC remains outstanding.

## 2026-12-15T16:16:31.3737328Z - First verified model-selected repair

- Captured fresh before, fault and after snapshots.
- Baseline and both models identified the image-reference failure using identical shared inputs.
- All participants abstained on the before/after controls and selected the same fault proposal.
- Executed the 8B-selected proposal after dry-run, simulated approval and fresh live checks.
- Rollout completed; all 17 independent verification checks passed.
- Scenario was a blocked rollout with the original Pod remaining Ready.
- Evidence: evidence/16-end-to-end-20261215T160618Z.
- Separate participant repair trials, broader fault coverage and repeated evaluation remain outstanding.

## 2026-12-15T16:45:42.7697195Z - Restricted Kubernetes identities validated

- Added separate namespace-scoped collector and executor roles and service accounts.
- Executor patch permission is restricted to productcatalogservice.
- All 24 impersonated permission checks passed.
- Generated short-lived local credentials and verified both authenticated identities.
- Restricted collector completed successfully with exit code 0.
- All 10 actual API checks passed; forbidden operations returned HTTP 403.
- Credential files remain ignored and outside committed evidence.
- Evidence: evidence/17-rbac-20261215T162500Z.
- Fresh repair execution under restricted credentials remains to be validated.

## 2026-12-15T17:23:56.5157523Z - Restricted participant repairs verified

- Added reusable independent recovery verification and a versioned development trial runner.
- All 98 Windows unit tests passed.
- Baseline, 14B and 8B each completed a fresh repair using restricted identities.
- Every trial passed dry-run, applied the repair and passed all 18 recovery checks.
- Before/after controls abstained; no operator cleanup reset was required.
- Trials cover one image-pull fault scenario, with one run per participant.
- Participant summary: evidence/22-repair-summary-20261215T172347Z/participant-summary.json.
- Broader fault coverage, repeated evaluation and additional safety experiments remain outstanding.
