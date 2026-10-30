# k8s-llm-remediation-agent

**An LLM-Based Agent for Root-Cause Analysis and Safe Automated Remediation in Kubernetes**

Final year project, BSc Computer Science, London South Bank University.

**Author:** Polina Kaida | **Supervisor:** George Bamfo
**Submission deadline:** Thursday 29 April 2027

## Overview

This project builds and evaluates an agent that uses locally hosted, open-weight language models to diagnose faults in a local Kubernetes cluster and propose fixes. Every proposed action passes through a safety layer before it can be executed. The agent is compared with a transparent rule-based baseline under controlled experimental conditions.

## Research question

**Main question:** How accurately and reliably can locally hosted open-weight language models diagnose and safely remediate known Kubernetes faults, compared with a rule-based baseline, under controlled experimental conditions?

**Supporting questions:**

1. How does model choice or size affect root-cause accuracy and remediation success?
2. How much does the safety layer reduce unsafe execution, and what does it cost in recovery time?
3. Which fault types are hardest for the agent, and why?

See [docs/research-questions.md](docs/research-questions.md) for details.

## Planned system

1. **Observe:** collect pod status, events, logs and metrics.
2. **Diagnose:** a local model returns a structured diagnosis (cause, evidence, confidence).
3. **Propose:** the model selects one typed action from a fixed catalogue. It never writes shell commands.
4. **Enforce safety policy:** validate target, parameters, permissions and approval requirements.
5. **Execute and verify:** apply the action and check recovery independently.

## Planned technology

- Docker and kind (local Kubernetes)
- An open-source microservices demo application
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
baseline/   rule-based diagnostic engine
eval/       experiment runner and analysis
results/    raw experiment results (JSONL)
docs/       research questions, notes and report drafts
```

## Status

Early development (setup phase). All experiments run in an isolated local environment with no real user data.

## Licence

All rights reserved until the project has been assessed.
