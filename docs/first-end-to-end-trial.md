# First end-to-end development trial

Trial: evidence/16-end-to-end-20261215T160618Z.

A nonexistent image tag blocked the productcatalogservice rollout. The original Ready Pod remained available.

| Stage | Baseline | Qwen3 8B | Qwen3 14B | Proposal |
|---|---|---|---|---|
| Before | No matching rule | No matching fault | No matching fault | All abstained |
| Fault | Image reference not found | Image reference not found | Image reference not found | Same restore action |
| After | No matching rule | No matching fault | No matching fault | All abstained |

All participants used identical shared-view files for each stage.

The 8B-selected proposal passed server-side dry-run and was applied with simulated approval after fresh live ownership checks.

Independent verification passed 17 checks covering identity, image restoration, rollout state, failed-Pod removal and homepage HTTP/content.

Repair execution was evaluated for 8B in this trial. Baseline and 14B repair execution require separate trials.

This is one development scenario. Service outage during the fault was not measured, and these observations do not establish comparative accuracy or performance.
