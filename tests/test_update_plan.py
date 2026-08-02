import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "deploy" / "update_plan.py"
SPEC = importlib.util.spec_from_file_location("update_plan", SCRIPT)
assert SPEC and SPEC.loader
update_plan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update_plan)


def git(repository, *args):
    return subprocess.run(
        ["git", "-C", str(repository), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit(repository, message, filename, content):
    (repository / filename).write_text(content)
    git(repository, "add", filename)
    git(repository, "commit", "-m", message)
    return git(repository, "rev-parse", "HEAD")


def test_builds_declarative_plan_from_commit_messages(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.com")
    old_revision = commit(tmp_path, "Initial", "one", "one")
    new_revision = commit(
        tmp_path,
        """Calendar update

!!!BEGIN UPDATE AUTO CHANGER!!!
SUMMARY: Add persistent calendar events
AUTO: python-environment
ADDENV: PIGION_GOOGLE_CALENDAR_ID = $input
ADDENV: PIGION_GOOGLE_CALENDAR_SYNC_SECONDS = 60
REPROCESS: google-calendar --from=current-date --status=all
USER: Update the iPhone Shortcut.
!!!END UPDATE AUTO CHANGER!!!""",
        "two",
        "two",
    )

    plan = update_plan.build_plan(tmp_path, old_revision, new_revision)

    assert plan["automatic_modules"] == ["application", "python-environment"]
    assert plan["summaries"] == ["Add persistent calendar events"]
    assert plan["user_actions"] == ["Update the iPhone Shortcut."]
    assert plan["reprocess"] == ["google-calendar --from=current-date --status=all"]
    assert plan["add_env"] == [
        "PIGION_GOOGLE_CALENDAR_ID=$input",
        "PIGION_GOOGLE_CALENDAR_SYNC_SECONDS=60",
    ]
    assert plan["marked_commits"] == [new_revision]


def test_rejects_unknown_automatic_module(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.com")
    old_revision = commit(tmp_path, "Initial", "one", "one")
    new_revision = commit(
        tmp_path,
        """Unsafe update

!!!BEGIN UPDATE AUTO CHANGER!!!
AUTO: arbitrary-shell-command
!!!END UPDATE AUTO CHANGER!!!""",
        "two",
        "two",
    )

    with pytest.raises(update_plan.UpdatePlanError, match="unknown AUTO module"):
        update_plan.build_plan(tmp_path, old_revision, new_revision)


def test_rejects_invalid_reprocess_subflags(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.com")
    old_revision = commit(tmp_path, "Initial", "one", "one")
    new_revision = commit(
        tmp_path,
        """Bad reprocess

!!!BEGIN UPDATE AUTO CHANGER!!!
REPROCESS: google-calendar --from=current-date --execute=anything
!!!END UPDATE AUTO CHANGER!!!""",
        "two",
        "two",
    )

    with pytest.raises(update_plan.UpdatePlanError, match="invalid REPROCESS subflags"):
        update_plan.build_plan(tmp_path, old_revision, new_revision)


def test_rejects_unsafe_addenv_key(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.com")
    old_revision = commit(tmp_path, "Initial", "one", "one")
    new_revision = commit(
        tmp_path,
        """Unsafe environment update

!!!BEGIN UPDATE AUTO CHANGER!!!
ADDENV: LD_PRELOAD = /tmp/injected.so
!!!END UPDATE AUTO CHANGER!!!""",
        "two",
        "two",
    )

    with pytest.raises(update_plan.UpdatePlanError, match="invalid ADDENV key"):
        update_plan.build_plan(tmp_path, old_revision, new_revision)
