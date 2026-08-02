import importlib.util
import os
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "deploy" / "update_env.py"
SPEC = importlib.util.spec_from_file_location("update_env", SCRIPT)
assert SPEC and SPEC.loader
update_env = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update_env)


def test_updates_environment_atomically_without_changing_other_values(tmp_path):
    environment = tmp_path / "pigion.env"
    environment.write_text("PIGION_API_KEY=keep-me\n# comment\nPIGION_PORT=8787\n")
    environment.chmod(0o640)

    update_env.set_value(environment, "PIGION_PORT", "9999")
    update_env.set_value(environment, "PIGION_GOOGLE_CALENDAR_ENABLED", "true")

    assert environment.read_text() == (
        "PIGION_API_KEY=keep-me\n# comment\nPIGION_PORT=9999\nPIGION_GOOGLE_CALENDAR_ENABLED=true\n"
    )
    assert update_env.get_value(environment, "PIGION_API_KEY") == "keep-me"
    assert os.stat(environment).st_mode & 0o777 == 0o640


def test_rejects_unsafe_keys_and_values(tmp_path):
    environment = tmp_path / "pigion.env"
    environment.write_text("")

    with pytest.raises(ValueError, match="unsupported environment key"):
        update_env.set_value(environment, "LD_PRELOAD", "/tmp/injected.so")
    with pytest.raises(ValueError, match="contain no whitespace"):
        update_env.set_value(environment, "PIGION_VALUE", "two words")
