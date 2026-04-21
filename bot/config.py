"""
config.py — Load and save config.json with defaults.
"""

import json
import os
from typing import Any

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config.json")

DEFAULTS: dict[str, Any] = {
    "phone": "+50258185605",
    "country_code": "+502",
    "actimo_url": "https://disresa.actimo.com",
    "schedule_hour": 8,
    "schedule_minute": 0,
    "headless": True,
    "read_delay_ms": 2500,
    "enabled": True,
    "log_level": "INFO",
    "session_cookies": [],
}


def load_config() -> dict[str, Any]:
    if not os.path.exists(CONFIG_PATH):
        save_config(DEFAULTS)
        return dict(DEFAULTS)
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    # Fill missing keys with defaults
    merged = {**DEFAULTS, **data}
    return merged


def save_config(config: dict[str, Any]) -> None:
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
