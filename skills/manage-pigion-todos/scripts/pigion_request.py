#!/usr/bin/env python3
"""Send one natural-language request to the Pigion todo assistant."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_CONFIG = Path.home() / ".config" / "pigion" / "config.json"
DEFAULT_SERVER_URL = "http://pigion:8787"


def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read configuration from {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Configuration in {path} must be a JSON object")
    return value


def resolve_settings(args: argparse.Namespace) -> tuple[str, str | None, Path]:
    config_path = args.config or Path(os.environ.get("PIGION_DESKTOP_CONFIG", DEFAULT_CONFIG))
    config = load_config(config_path)
    server_url = (
        args.server_url
        or os.environ.get("PIGION_SERVER_URL")
        or config.get("server_url")
        or DEFAULT_SERVER_URL
    )
    api_key = os.environ.get("PIGION_API_KEY") or config.get("api_key")
    return str(server_url).rstrip("/"), str(api_key) if api_key else None, config_path


def make_payload(request_text: str, session_id: str) -> dict[str, str]:
    return {"text": request_text, "session_id": session_id, "client": "codex-skill"}


def send(server_url: str, api_key: str, payload: dict[str, str], timeout: float) -> str:
    request = urllib.request.Request(
        f"{server_url}/api/v1/voice",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Pigion-Key": api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Pigion returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach Pigion at {server_url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError(
            "Pigion timed out. Do not automatically retry a mutation; list todos first."
        ) from exc
    if not isinstance(body, dict) or not isinstance(body.get("response"), str):
        raise RuntimeError("Pigion returned an invalid response body")
    return body["response"]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", help="Natural-language todo request to send")
    parser.add_argument("--session-id", default=os.environ.get("PIGION_SESSION_ID", "codex"))
    parser.add_argument("--config", type=Path, help="Desktop-compatible JSON config path")
    parser.add_argument("--server-url", help="Override the configured Pigion URL")
    parser.add_argument("--timeout", type=float, default=90, help="HTTP timeout in seconds")
    parser.add_argument("--dry-run", action="store_true", help="Print the payload without sending")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        server_url, api_key, config_path = resolve_settings(args)
        payload = make_payload(args.request, args.session_id)
        if args.dry_run:
            print(json.dumps({"url": f"{server_url}/api/v1/voice", "payload": payload}, indent=2))
            return 0
        if not api_key:
            raise ValueError(
                "PIGION_API_KEY is missing. Set it in the environment or add api_key to "
                f"{config_path}."
            )
        print(send(server_url, api_key, payload, args.timeout))
        return 0
    except (RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
