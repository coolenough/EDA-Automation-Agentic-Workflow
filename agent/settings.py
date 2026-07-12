import json
import os
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(__file__).resolve().parent.parent / "settings.json"

DEFAULT_SETTINGS: dict[str, Any] = {
    "provider": "openai",
    "model": "openai/gpt-oss-20b",
    "model_api_key": "",
    "model_base_url": "https://router.huggingface.co/v1",
    "heavy_model": "gpt-4o",
    "light_model": "gpt-4o-mini",
    "python_interpreter": "python",
}


def load_settings() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return DEFAULT_SETTINGS.copy()

    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as handle:
            loaded = json.load(handle)
        merged = DEFAULT_SETTINGS.copy()
        merged.update({k: v for k, v in loaded.items() if v is not None})
        return merged
    except Exception:
        return DEFAULT_SETTINGS.copy()


def save_settings(settings: dict[str, Any]) -> None:
    merged = DEFAULT_SETTINGS.copy()
    merged.update({k: v for k, v in settings.items() if v is not None})
    with CONFIG_PATH.open("w", encoding="utf-8") as handle:
        json.dump(merged, handle, indent=2)


def apply_settings(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = load_settings() if settings is None else settings
    os.environ["provider"] = str(payload.get("provider", ""))
    os.environ["model"] = str(payload.get("model", ""))
    os.environ["model_api_key"] = str(payload.get("model_api_key", ""))
    os.environ["model_base_url"] = str(payload.get("model_base_url", ""))
    os.environ["heavy_model"] = str(payload.get("heavy_model", ""))
    os.environ["light_model"] = str(payload.get("light_model", ""))
    os.environ["python_interpreter"] = str(payload.get("python_interpreter", "python"))
    return payload
