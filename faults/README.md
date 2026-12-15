# Image-pull fault scenario

## Target
- Context: kind-rca-lab
- Namespace: boutique
- Deployment: productcatalogservice
- Container: server

## Fault
- Replace the verified v0.10.7 image tag with nonexistent tag v0.10.7001.
- Confirm registry NotFound events and ErrImagePull or ImagePullBackOff.
- The rolling update stalls while the original Pod can remain Ready.

## Procedure
1. Create a fresh trial folder with ground-truth and diagnostic subfolders.
2. Save the original Deployment as ground-truth/original-deployment.json.
3. Confirm the starting rollout is complete and capture diagnostic/before.json.
4. Run the injection command and confirm the intended image-pull failure.
5. Capture diagnostic/fault.json, retaining any unavailable-log errors.
6. Run reset, wait for rollout completion and failed-Pod deletion.
7. Capture diagnostic/after.json and independently verify the restored state.

## Commands from the repository root
    .\.venv\Scripts\python.exe -m faults.image_pull inject --trial $trial
    .\.venv\Scripts\python.exe -m faults.image_pull reset --trial $trial

## Evidence separation
- Only diagnostic captures are intended as diagnostic inputs.
- Ground-truth snapshots, action records and verification results are kept separately.
- These scripts are operator controls; the agent safety layer remains planned.

## First trial outcome
- Injection confirmed by registry NotFound and image-pull failure events.
- Original Pod was Ready in the fault snapshot.
- Original image restored; rollout completed; all eight verification checks passed.
- Homepage returned HTTP 200 after reset.
- Application HTTP availability during the fault was not measured.
- One trial has been verified; repeated evaluation remains outstanding.
