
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
