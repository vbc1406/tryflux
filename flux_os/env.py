"""Environment helpers shared by the CLI and the server."""

from __future__ import annotations

import os


def env_bool(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")
