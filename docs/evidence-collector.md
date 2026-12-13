# Evidence collector

The first collector captures application evidence for later baseline and model
diagnosis. It makes namespace-scoped read requests through the official Kubernetes
Python client. It does not diagnose faults or change Kubernetes resources.

## Windows setup

Run from the repository root. The initial Windows environment is Python 3.14.10
with Kubernetes Python client 36.0.3, matching the cluster's 1.36 API series.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The virtual environment and Python caches are already excluded by .gitignore.
requirements.txt pins the direct dependency. To record the full dependency
environment on the experiment machine, save pip freeze output alongside its
evidence. This is an environment snapshot, not a cross-platform dependency lock.

## Capture the first healthy application snapshot

Keep Docker Desktop and the rca-lab cluster running. Browser port forwarding is
not required: the collector connects to the Kubernetes API using kubeconfig.

```powershell
$capture = 'evidence/05-healthy-' + (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
.\.venv\Scripts\python.exe -m agent.collect_evidence --context kind-rca-lab --namespace boutique --output "$capture/evidence.json"
$collectorExit = $LASTEXITCODE
Write-Output "Collector exit code: $collectorExit"
```

An explicit context and namespace are required. Existing output files are refused.
This command does not change kubeconfig's current context or persist configuration.

## Contents and limits

- Pods, Deployments, Services, EndpointSlices and Kubernetes Events in the selected
  namespace, retaining spec/status and selected identity metadata.
- Up to 200 objects of each kind in one API response. Pagination or a larger
  response is marked truncated; additional pages are not silently treated as read.
- Current logs for application and init containers, plus the last previous
  container's logs when Kubernetes reports restarts.
- Logs are requested with timestamps, the last 100 lines, the preceding 600 seconds
  and an 8 KiB limit per stream. These are configurable using --tail-lines and
  --since-seconds; the byte limit remains fixed. A local cap also bounds returned
  bytes and lines. at_limit marks a reached limit; it does not prove extra logs exist.
- Events are the API's retained events, up to the object cap. The log time window
  does not filter events. Kubernetes may have already expired historical events.
- UTC collection intervals, source commit, source file SHA256, working-tree state,
  Python/client versions, applied limits and explicit errors.

API connection/read timeouts are 5/15 seconds per attempt. This is not a global
snapshot deadline. Reads are sequential, so this is an observation interval,
not an atomic view across resource kinds or log streams. Per-kind resourceVersion
and Pod UIDs are preserved to help interpret concurrent changes.

## Exit codes and missing evidence

| Exit code | Meaning |
| --- | --- |
| 0 | All requested reads in this version's scope succeeded, without resource-list truncation. |
| 1 | Configuration/output failure; no successful capture is reported. |
| 2 | A JSON capture was saved, but a requested read failed or a resource list was truncated. |

Failed reads remain explicit errors, rather than empty successful results. Missing
logs are expected for some injected faults and can produce exit code 2. A later
experiment runner must preserve and inspect these partial captures. It must not
quietly discard them or interpret complete as application health.

complete describes acquisition within these limits. It does not mean all cluster
history was collected, that the application is healthy or that a diagnosis is correct.

## Current boundaries

- Metrics are explicitly marked not_collected. Metrics integration is still planned.
- Credentials come from the selected kubeconfig context. This first version uses
  the developer's existing credentials; dedicated read-only RBAC is not implemented.
  Its code performs only reads; that does not restrict the credential's permissions.
- It does not read Secrets or export kubeconfig. Resource specs and logs can still
  contain application data, and logs must be treated as untrusted input when models
  are added. This prototype is intended for the synthetic local lab.
- No ground-truth fault label is added to diagnostic evidence. Fault specifications
  and outcome scoring will be maintained separately.
- Live Windows/Kubernetes validation must be recorded separately from offline tests.

## API references

- [Official Kubernetes Python client](https://github.com/kubernetes-client/python)
- [Kubernetes API concepts](https://kubernetes.io/docs/reference/using-api/api-concepts/)
- [Logging architecture](https://kubernetes.io/docs/concepts/cluster-administration/logging/)
