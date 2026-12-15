# Local Ollama JSON client

## Interface
- agent.ollama_client.chat_json sends non-streaming requests to localhost:11434.
- Defaults: context 4096, output budget 512 tokens, temperature 0, seed 42 and thinking disabled.
- Returns the request, raw response, parsed JSON object, wall time and source hash.
- Does not execute model output.

## Failure handling
- Rejects incomplete generations, mismatched models, malformed JSON and unexpected tool calls.
- Bounds response size to 1 MiB.
- Exposes request and response details through OllamaError for callers to record.
- Does not automatically retry failed requests.
- Domain-schema validation and action-policy enforcement belong to the caller.

## Reproduce the smoke check
Choose a fresh output filename: existing evidence is never overwritten.

    .\.venv\Scripts\python.exe -m agent.smoke_ollama --request evidence/10-ollama14b-smoke-20261215T141031Z/request.json --output results/ollama-smoke.json

## Validation
- Combined collector, baseline and client suite: 31 passing Windows tests.
- Both Qwen3 models passed API structured-output checks at context 4096.
- Ollama reported 100% GPU placement for both models.
- Python client additionally passed a live 14B smoke check.
- The smoke runner independently checks the two expected fields and their types.
- Failed client calls are retained as error records by the runner.

## Scope
These checks establish API connectivity and basic structured-output functionality.
Kubernetes diagnosis, controlled latency comparisons and peak-VRAM measurements remain separate work.
