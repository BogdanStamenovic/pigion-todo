#!/usr/bin/env python3
"""Read trusted, declarative Pigion update instructions from Git commit messages."""

import argparse
import json
import shlex
import subprocess
from pathlib import Path

BEGIN = "!!!BEGIN UPDATE AUTO CHANGER!!!"
END = "!!!END UPDATE AUTO CHANGER!!!"
ALLOWED_MODULES = {"application", "python-environment", "systemd"}
ALLOWED_REPROCESS = {"google-calendar"}


class UpdatePlanError(ValueError):
    pass


def _commit_messages(
    repository: Path, old_revision: str, new_revision: str
) -> list[tuple[str, str]]:
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "log",
            "--reverse",
            "--format=%H%x1f%B%x1e",
            f"{old_revision}..{new_revision}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    commits = []
    for record in result.stdout.split("\x1e"):
        record = record.strip()
        if not record:
            continue
        commit, separator, message = record.partition("\x1f")
        if not separator:
            raise UpdatePlanError("could not parse git log output")
        commits.append((commit, message))
    return commits


def build_plan(repository: Path, old_revision: str, new_revision: str) -> dict[str, object]:
    modules = ["application"]
    user_actions: list[str] = []
    summaries: list[str] = []
    reprocess: list[str] = []
    marked_commits: list[str] = []

    for commit, message in _commit_messages(repository, old_revision, new_revision):
        if message.count(BEGIN) != message.count(END):
            raise UpdatePlanError(f"commit {commit[:12]} has an incomplete update block")

        remainder = message
        found_block = False
        while BEGIN in remainder:
            _, remainder = remainder.split(BEGIN, 1)
            block, separator, remainder = remainder.partition(END)
            if not separator:
                raise UpdatePlanError(f"commit {commit[:12]} has an incomplete update block")
            found_block = True
            for raw_line in block.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                key, separator, value = line.partition(":")
                if not separator or not value.strip():
                    raise UpdatePlanError(
                        f"commit {commit[:12]} has an invalid update line: {line}"
                    )
                value = value.strip()
                if key == "AUTO":
                    if value not in ALLOWED_MODULES:
                        raise UpdatePlanError(
                            f"commit {commit[:12]} requests unknown AUTO module: {value}"
                        )
                    if value not in modules:
                        modules.append(value)
                elif key == "USER":
                    user_actions.append(value)
                elif key == "SUMMARY":
                    summaries.append(value)
                elif key == "REPROCESS":
                    tokens = shlex.split(value)
                    if not tokens or tokens[0] not in ALLOWED_REPROCESS:
                        raise UpdatePlanError(
                            f"commit {commit[:12]} requests unknown REPROCESS module"
                        )
                    flags = set(tokens[1:])
                    allowed_flags = {
                        "--from=current-date",
                        "--from=all",
                        "--status=pending",
                        "--status=all",
                    }
                    if not flags <= allowed_flags:
                        raise UpdatePlanError(
                            f"commit {commit[:12]} has invalid REPROCESS subflags"
                        )
                    from_flags = flags & {"--from=current-date", "--from=all"}
                    status_flags = flags & {"--status=pending", "--status=all"}
                    if len(from_flags) != 1 or len(status_flags) != 1 or len(tokens) != 3:
                        raise UpdatePlanError(
                            f"commit {commit[:12]} must specify one --from and one --status"
                        )
                    canonical = f"{tokens[0]} {next(iter(from_flags))} {next(iter(status_flags))}"
                    if canonical not in reprocess:
                        reprocess.append(canonical)
                else:
                    raise UpdatePlanError(f"commit {commit[:12]} has unknown update key: {key}")
        if found_block:
            marked_commits.append(commit)

    return {
        "from_revision": old_revision,
        "to_revision": new_revision,
        "automatic_modules": modules,
        "user_actions": user_actions,
        "summaries": summaries,
        "reprocess": reprocess,
        "marked_commits": marked_commits,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("old_revision")
    parser.add_argument("new_revision")
    parser.add_argument(
        "--field", choices=("automatic_modules", "user_actions", "summaries", "reprocess")
    )
    args = parser.parse_args()

    try:
        plan = build_plan(args.repository, args.old_revision, args.new_revision)
    except (subprocess.CalledProcessError, UpdatePlanError) as exc:
        parser.error(str(exc))

    if args.field:
        for value in plan[args.field]:
            print(value)
    else:
        print(json.dumps(plan, indent=2))


if __name__ == "__main__":
    main()
