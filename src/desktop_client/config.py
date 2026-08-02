import json
import os
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_config_dir


@dataclass(frozen=True)
class ClientConfig:
    server_url: str
    api_key: str
    whisper_model: str = "base.en"
    language: str | None = None
    silence_seconds: float = 1.3
    silence_threshold: float = 0.015
    max_record_seconds: float = 30.0

    @classmethod
    def load(cls, path: Path | None = None) -> "ClientConfig":
        config_path = path or Path(
            os.environ.get(
                "PIGION_DESKTOP_CONFIG",
                Path(user_config_dir("pigion")) / "config.json",
            )
        )
        values: dict[str, object] = {}
        if config_path.exists():
            values = json.loads(config_path.read_text(encoding="utf-8"))
        if value := os.environ.get("PIGION_SERVER_URL"):
            values["server_url"] = value
        if value := os.environ.get("PIGION_API_KEY"):
            values["api_key"] = value
        if "server_url" not in values or "api_key" not in values:
            raise ValueError(
                f"Create {config_path} from config/desktop.example.json, or set "
                "PIGION_SERVER_URL and PIGION_API_KEY."
            )
        return cls(**values)  # type: ignore[arg-type]
