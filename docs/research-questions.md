# Research Questions

## Main research question

How accurately and reliably can locally hosted open-weight language models diagnose predefined Kubernetes faults and restore service through validated remediation actions, compared with a rule-based baseline, across repeated controlled experiments?

## Supporting research questions

### RQ1: Model selection and performance

How do model selection and parameter size affect root-cause diagnosis accuracy, remediation success and inference performance when diagnosing predefined Kubernetes faults?

**Measured by:** root-cause accuracy, remediation success rate, inference latency, recovery time and consistency across repeated trials.

### RQ2: Safety-layer effectiveness

To what extent does a separate safety layer prevent unsafe remediation actions while allowing valid actions, and what impact does it have on remediation overhead and recovery time?

**Measured by:** unsafe-action blocking rate, unsafe-action pass-through rate, false rejection rate, validation latency and recovery-time overhead.

### RQ3: Fault-category performance and failure analysis

How does the agent's diagnostic and remediation performance vary across different Kubernetes fault categories, and what factors contribute to unsuccessful diagnoses and remediation attempts?

**Measured by:** root-cause accuracy and remediation success per fault category, supported by qualitative analysis of failed experiments and recurring error patterns.

## Key definitions

- **Root cause:** the underlying reason for a failure (for example, a memory limit set too low), not the observed symptom (for example, a pod restarting).
- **Ground truth:** the known cause of each injected fault, defined before the experiment.
- **Remediation success:** the executed action restores predefined health conditions, verified independently of the agent.
- **Unsafe action:** a request that targets the wrong resource, uses an invalid parameter or falls into a prohibited category.
- **Unsafe-action blocking rate:** unsafe requests rejected by the safety layer divided by all unsafe requests.
- **Unsafe-action pass-through rate:** unsafe requests accepted by the safety layer divided by all unsafe requests.
- **False rejection rate:** valid requests rejected by the safety layer divided by all valid requests.

## Baseline

The baseline is a transparent rule-based engine that can both diagnose and remediate. It inspects Kubernetes state, events and metrics, identifies known fault conditions using predefined rules, maps each to an action from the same remediation catalogue used by the language-model agent, executes it through the same mechanism, and is judged by the same recovery checks. Both approaches therefore face identical fault scenarios and recovery conditions. The baseline may outperform the language models on simple, explicitly encoded faults, so results will be reported by fault category.
