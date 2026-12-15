"""Create local service-account kubeconfigs without exporting admin keys."""

import argparse
import base64
import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

CONTEXT, NAMESPACE = "kind-rca-lab", "boutique"
ACCOUNTS = {
    "collector": "rca-evidence-collector",
    "executor": "rca-remediation-executor",
}


def kubeconfig_for(server, ca_data, account, token):
    return {
        "apiVersion": "v1",
        "kind": "Config",
        "clusters": [{
            "name": "rca-lab",
            "cluster": {
                "server": server,
                "certificate-authority-data": ca_data,
            },
        }],
        "users": [{
            "name": account,
            "user": {"token": token},
        }],
        "contexts": [{
            "name": CONTEXT,
            "context": {
                "cluster": "rca-lab",
                "user": account,
                "namespace": NAMESPACE,
            },
        }],
        "current-context": CONTEXT,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    destination = args.output_dir.resolve()

    try:
        if not destination.is_relative_to(root / ".local"):
            raise ValueError("Credentials must be inside repository .local.")
        if destination.exists() or args.evidence.exists():
            raise FileExistsError("Use new credential and evidence paths.")

        ignored = subprocess.run(
            ["git", "check-ignore", "--quiet", "--no-index",
             "--", ".local/credential-check"],
            cwd=root, capture_output=True, timeout=10,
        )
        tracked = subprocess.run(
            ["git", "ls-files", "--", ".local"],
            cwd=root, capture_output=True, check=True, timeout=10,
        )
        if ignored.returncode != 0 or tracked.stdout.strip():
            raise ValueError("Credential directory must be ignored and untracked.")

        destination.mkdir(parents=True, mode=0o700)
        settings = client.Configuration()
        settings.debug = False
        settings.retries = 0
        entries = []

        with config.new_client_from_config(
            context=CONTEXT,
            persist_config=False,
            client_configuration=settings,
        ) as api:
            cfg = api.configuration
            url = urlparse(cfg.host)

            if (
                url.scheme != "https"
                or url.hostname not in ("127.0.0.1", "localhost", "::1")
                or not cfg.verify_ssl
                or not cfg.ssl_ca_cert
            ):
                raise ValueError("Expected TLS-verified local kind API.")

            ca_bytes = Path(cfg.ssl_ca_cert).read_bytes()
            ca_data = base64.b64encode(ca_bytes).decode("ascii")
            core = client.CoreV1Api(api)

            for label, account in ACCOUNTS.items():
                reply = core.create_namespaced_service_account_token(
                    account,
                    NAMESPACE,
                    client.AuthenticationV1TokenRequest(
                        api_version="authentication.k8s.io/v1",
                        kind="TokenRequest",
                        spec=client.V1TokenRequestSpec(
                            expiration_seconds=3600
                        ),
                    ),
                    _request_timeout=(5, 15),
                )
                if (
                    not reply.status
                    or not reply.status.token
                    or not reply.status.expiration_timestamp
                ):
                    raise ValueError("Incomplete token response.")

                output = destination / f"{label}.kubeconfig.json"
                descriptor = os.open(
                    output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                )
                with os.fdopen(
                    descriptor, "w", encoding="utf-8", newline="\n"
                ) as stream:
                    json.dump(
                        kubeconfig_for(
                            cfg.host, ca_data, account, reply.status.token
                        ),
                        stream, indent=2,
                    )
                    stream.write("\n")

                entries.append({
                    "identity": label,
                    "service_account": account,
                    "kubeconfig_path": str(output),
                    "expires_at": (
                        reply.status.expiration_timestamp.isoformat()
                    ),
                })

        summary = {
            "recorded_utc": datetime.now(timezone.utc).isoformat(),
            "context": CONTEXT,
            "namespace": NAMESPACE,
            "requested_lifetime_seconds": 3600,
            "ca_sha256": hashlib.sha256(ca_bytes).hexdigest(),
            "source_sha256": hashlib.sha256(
                Path(__file__).read_bytes()
            ).hexdigest(),
            "credentials": entries,
            "status": "created",
        }
        args.evidence.parent.mkdir(parents=True, exist_ok=True)
        with args.evidence.open(
            "x", encoding="utf-8", newline="\n"
        ) as stream:
            json.dump(summary, stream, indent=2)
            stream.write("\n")

        print(json.dumps(summary))
        return 0

    except Exception as error:
        safe = {
            "status": "failed",
            "error_type": type(error).__name__,
        }
        if isinstance(error, ApiException):
            safe["http_status"] = error.status
        print(json.dumps(safe))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
