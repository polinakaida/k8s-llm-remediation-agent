# Online Boutique local deployment

Prerequisites: Docker Desktop, kubectl and the running rca-lab kind cluster.

## Deploy from the repository root
    kubectl --context kind-rca-lab apply -k ./cluster/online-boutique
    kubectl --context kind-rca-lab -n boutique wait --for=condition=Available deployment --all --timeout=600s

## Access in a separate terminal
    kubectl --context kind-rca-lab -n boutique port-forward --address 127.0.0.1 service/frontend 8080:80

Open http://127.0.0.1:8080.

## Verified
- Initial snapshot: 12 available Deployments, 12 Ready Pods, zero restarts.
- Homepage: HTTP 200 and expected store name present.
- User confirmed browsing, adding to cart, checkout and an empty cart after checkout.

## Configuration
- Dedicated namespace: boutique.
- Kustomize configures the namespace and changes frontend-external to ClusterIP.
- Upstream manifest is unchanged; provenance is recorded in SOURCE.md.
- Evidence includes runtime image IDs in pods.json.
- Redis is pinned by SHA256 digest in kustomization.yaml.

## Outstanding
- Automate application-level checks before controlled fault experiments.
- Implement evidence collection, diagnosis, safety validation and fault recovery.

