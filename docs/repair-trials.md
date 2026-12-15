# Restricted participant repair trials

The baseline, Qwen3 8B and Qwen3 14B each completed a fresh image-pull repair trial.

| Participant | Evidence directory | Verification |
|---|---|---|
| Baseline | evidence/19-baseline-repair-20261215T170920Z | 18 checks passed |
| Qwen3 14B | evidence/20-14b-repair-20261215T171925Z | 18 checks passed |
| Qwen3 8B | evidence/21-8b-restricted-repair-20261215T172125Z | 18 checks passed |

Each trial used restricted collector and executor credentials. Operator credentials were used for fault injection and orchestration. No cleanup reset was required.

All participants diagnosed the missing image reference, selected the approved restore action, passed dry-run and completed the repair. Before/after controls produced abstentions.

Each diagnostic result and proposal is linked by hash to its own trial input. The trials use separate fresh snapshots.

The runner is scripts/run_repair_trial.ps1. Independent verification is implemented in eval/verify_recovery.py.

Validation includes 98 passing Windows unit tests. The verifier was also checked against the earlier 8B trial.

Scope: one development trial per participant for one blocked-rollout scenario. These results do not establish general accuracy, safety rates or comparative performance.
