# k8s-llm-remediation-agent

**An LLM-Based Agent for Root-Cause Analysis and Safe Automated Remediation in Kubernetes**

Final year project, BSc Computer Science, London South Bank University.

**Author:** Polina Kaida | **Supervisor:** George Bamfo
**Submission deadline:** Thursday 29 April 2027

## Overview

This project builds and evaluates an agent that uses locally hosted, open-weight language models to diagnose faults in a local Kubernetes cluster and propose fixes. Every proposed action passes through a safety layer before it can be executed. The agent is compared with a transparent rule-based baseline (which also diagnoses and remediates, using the same action catalogue and recovery checks) under controlled experimental conditions.

## Research question

**Main question:** How accurately and reliably can locally hosted open-weight language models diagnose predefined Kubernetes faults and restore service through validated remediation actions, compared with a rule-based baseline, across repeated controlled experiments?

**Supporting questions:**

1. **RQ1:** How do model selection and parameter size affect root-cause diagnosis accuracy, remediation success and inference performance?
2. **RQ2:** To what extent does a separate safety layer prevent unsafe remediation actions while allowing valid actions, and what impact does it have on remediation overhead and recovery time?
3. **RQ3:** How does performance vary across Kubernetes fault categories, and what factors contribute to unsuccessful diagnoses and remediation attempts?

See [docs/research-questions.md](docs/research-questions.md) for details.

## Planned system

1. **Observe:** collect pod status, events, logs and metrics.
2. **Diagnose:** a local model returns a structured diagnosis (cause, evidence, confidence).
3. **Propose:** the model selects one typed action from a fixed catalogue. It never writes shell commands.
4. **Enforce safety policy:** validate target, parameters, permissions and approval requirements.
5. **Execute and verify:** apply the action and check recovery independently.

## Planned technology

- Docker and kind (local Kubernetes)
- Online Boutique v0.10.7 (synthetic microservices workload)
- Prometheus and Grafana (monitoring), installed with Helm
- Python and the Kubernetes Python client
- Ollama with open-weight language models
- Custom fault-injection scripts (Chaos Mesh optional)

## Planned repository structure

```
cluster/    kind and Helm configuration
faults/     fault injection, reset scripts and specifications
agent/      evidence collection and model calls
safety/     action catalogue, policy and validation
baseline/   rule-based diagnostic and remediation engine
eval/       experiment runner and analysis
results/    raw experiment results (JSONL)
docs/       research questions, notes and report drafts
```

## Status

Early development. The local kind cluster and Online Boutique are deployed and verified, with setup evidence and manual checkout results recorded in [docs/progress-log.md](docs/progress-log.md).

The first Python evidence collector has passed 10 tests on Windows and completed a live capture from the local Kubernetes lab. See [docs/evidence-collector.md](docs/evidence-collector.md) for setup, usage and collection limits.

The first rule-based diagnostic module identifies registry image-reference failures. Both local Qwen3 models now produce structured diagnoses from the same compact inputs as the baseline. Development checks cover one image-pull fault and its before/after controls. See [model diagnosis](docs/model-diagnosis.md). Action proposals, safety enforcement and automated remediation remain planned. All experiments run in an isolated local environment with no real user data.

## Licence

All rights reserved until the project has been assessed.
