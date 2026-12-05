"""Read-only HTTP smoke check through the deployed Web entry point; never prints bodies."""

import argparse
import json
import time
import urllib.error
import urllib.request


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="http://localhost:3000")
    parser.add_argument("--wait-seconds", type=int, default=180)
    args = parser.parse_args()
    origin = args.origin.rstrip("/")
    if not origin.startswith(("http://", "https://")):
        raise SystemExit("Origin must be an HTTP(S) URL")
    # Avoid forwarding this health check through a machine-wide proxy.
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    checks = {
        "/api/v1/health/live": lambda data: data.get("status") == "ok",
        "/api/v1/health/ready": lambda data: data.get("status") == "ok",
        "/api/v1/site": lambda data: bool(data.get("name"))
        and data.get("payment_provider") in {"disabled", "sandbox"},
    }
    deadline = time.monotonic() + max(1, min(args.wait_seconds, 600))
    for path, validate in checks.items():
        while True:
            try:
                with client.open(origin + path, timeout=5) as response:
                    body = response.read(65537)
                    if response.status != 200 or len(body) > 65536:
                        raise ValueError
                    data = json.loads(body)
                    if not isinstance(data, dict) or not validate(data):
                        raise ValueError
                print(f"PASS {path}")
                break
            except (OSError, ValueError, urllib.error.URLError):
                if time.monotonic() >= deadline:
                    raise SystemExit(
                        f"FAIL {path}: unavailable or unexpected response"
                    ) from None
                time.sleep(1)
    print(
        "PASS Web proxy / API / PostgreSQL / Redis readiness; not a full browser or storage test"
    )


if __name__ == "__main__":
    main()
