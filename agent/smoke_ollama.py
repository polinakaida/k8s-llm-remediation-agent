"""Replay a saved structured-output smoke request through the Python client."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from agent import ollama_client


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        raise SystemExit("Output already exists; choose a new evidence file.")
    record = {
        "test_kind": "structured_output_smoke",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "source_sha256": hashlib.sha256(Path(ollama_client.__file__).read_bytes()).hexdigest(),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "passed": False,
    }
    try:
        raw = args.request.read_bytes()
        request = json.loads(raw.decode("utf-8-sig"))
        record["input_request_sha256"] = hashlib.sha256(raw).hexdigest()
        if (set(request) != {"model", "messages", "format", "stream", "think", "keep_alive", "options"}
                or request["stream"] is not False or request["keep_alive"] != "5m"
                or set(request["options"]) != {"num_ctx", "num_predict", "seed", "temperature"}):
            raise ValueError("Saved request contains unsupported settings.")
        options = request["options"]
        result = ollama_client.chat_json(
            request["model"], request["messages"], request["format"],
            num_ctx=options["num_ctx"], num_predict=options["num_predict"],
            seed=options["seed"], temperature=options["temperature"],
            think=request["think"],
        )
        record.update(result)
        data = result["parsed"]
        record["schema_valid"] = (
            set(data) == {"service", "replicas"}
            and type(data["service"]) is str and type(data["replicas"]) is int
        )
        record["values_correct"] = data == {"service": "catalogue", "replicas": 2}
        record["passed"] = record["schema_valid"] and record["values_correct"]
    except ollama_client.OllamaError as error:
        record.update(
            request=error.request, response=error.response,
            error={"kind": error.kind, "message": str(error)},
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        record["error"] = {"kind": "input_or_runner_error", "message": str(error)}
    record["completed_at"] = datetime.now(timezone.utc).isoformat()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(record, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(json.dumps({
        "output": str(args.output), "passed": record["passed"],
        "error": record.get("error"), "wall_seconds": record.get("wall_seconds"),
    }))
    return 0 if record["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
