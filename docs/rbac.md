# Restricted Kubernetes identities

## Collector
- Service account: boutique/rca-evidence-collector.
- Reads Pods, Services, Events, Deployments, EndpointSlices and Pod logs in boutique.
- Cannot patch workloads, read Secrets, execute commands in Pods or access other namespaces.

## Executor
- Service account: boutique/rca-remediation-executor.
- Gets Pods and ReplicaSets in boutique for ownership validation.
- Gets and patches only the productcatalogservice Deployment.
- Cannot read other Deployments, read Secrets or patch other workloads.
- RBAC restricts resources and verbs; the Python policy enforces approved action parameters.

## Credentials
- Setup: scripts/setup_lab_credentials.py.
- Requests short-lived tokens and records server-reported expiry.
- Credential files stay inside the ignored .local directory.
- Kubeconfigs contain the cluster CA, endpoint and one service-account token.
- Restricted collection temporarily sets KUBECONFIG and restores its previous value afterwards.

## Validation
- All 24 impersonated permission checks passed.
- Both actual authenticated service-account usernames were verified.
- Restricted collector completed: 12 Pods, 12 Deployments, 12 Services, 12 EndpointSlices and 26 log streams.
- All 10 actual API checks passed, including permitted executor dry-run and forbidden requests returning HTTP 403.
- API verification patches contain only a name test and use server-side dry-run.
- Evidence: evidence/17-rbac-20261215T162500Z.

## Next validation
- Fresh baseline, 8B and 14B repairs passed using restricted identities; see docs/repair-trials.md.
