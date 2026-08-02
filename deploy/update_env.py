#!/usr/bin/env python3
"""Read or atomically update one key in a systemd EnvironmentFile."""

import argparse
import os
import re
import tempfile
from pathlib import Path

KEY_PATTERN = re.compile(r"^(?:PIGION_[A-Z0-9_]+|GEMINI_API_KEY)$")


def get_value(path: Path, key: str) -> str | None:
    prefix = f"{key}="
    for line in path.read_text().splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :]
    return None


def set_value(path: Path, key: str, value: str) -> None:
    if not KEY_PATTERN.fullmatch(key):
        raise ValueError(f"unsupported environment key: {key}")
    if not value or any(character.isspace() for character in value):
        raise ValueError("environment values must be non-empty and contain no whitespace")

    original = path.read_text().splitlines()
    prefix = f"{key}="
    replacement = f"{key}={value}"
    updated = []
    replaced = False
    for line in original:
        if line.startswith(prefix):
            if not replaced:
                updated.append(replacement)
                replaced = True
        else:
            updated.append(line)
    if not replaced:
        updated.append(replacement)

    file_stat = path.stat()
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w") as temporary_file:
            temporary_file.write("\n".join(updated) + "\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.chmod(temporary_path, file_stat.st_mode)
        os.chown(temporary_path, file_stat.st_uid, file_stat.st_gid)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("get", "set"))
    parser.add_argument("path", type=Path)
    parser.add_argument("key")
    parser.add_argument("value", nargs="?")
    args = parser.parse_args()

    if not KEY_PATTERN.fullmatch(args.key):
        parser.error(f"unsupported environment key: {args.key}")
    if args.action == "get":
        value = get_value(args.path, args.key)
        if value is None:
            raise SystemExit(1)
        print(value)
    else:
        if args.value is None:
            parser.error("set requires a value")
        try:
            set_value(args.path, args.key, args.value)
        except ValueError as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    main()
