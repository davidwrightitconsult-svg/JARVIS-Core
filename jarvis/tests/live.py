"""
Settings for the opt-in LIVE Claude tests (they make real, billed API calls).

They run only when JARVIS_LIVE_TESTS=1 and an Anthropic key is available,
either in the environment or in the server's .env. The .env is read into a
dict here and never loaded into os.environ, so a configured server cannot leak
its tokens, vault paths or feature flags into the rest of the suite.
"""

import os
from pathlib import Path

import pytest
from dotenv import dotenv_values


def setting(name: str, default: str | None = None) -> str | None:
    """The environment's value, else the one in ./.env, else default."""
    if os.getenv(name):
        return os.environ[name]
    env_file = Path.cwd() / ".env"
    value = dotenv_values(env_file).get(name) if env_file.is_file() else None
    return value or default


def enabled(*flags: str) -> bool:
    return (os.getenv("JARVIS_LIVE_TESTS") == "1" and bool(setting("ANTHROPIC_API_KEY"))
            and all(os.getenv(flag) == "1" for flag in flags))


def only_when_enabled(*flags: str):
    """A pytestmark that skips unless live tests are switched on (and any extra flags are 1)."""
    needed = " + ".join(("JARVIS_LIVE_TESTS=1", "ANTHROPIC_API_KEY", *(f"{f}=1" for f in flags)))
    return pytest.mark.skipif(not enabled(*flags), reason=f"live Claude test is opt-in ({needed})")


def use_live_key(monkeypatch) -> None:
    """For app-level live tests: give the app the key (and model) for this test only."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", setting("ANTHROPIC_API_KEY"))
    for name in ("CLAUDE_MODEL", "ANTHROPIC_WORKSPACE_ID"):
        if setting(name):
            monkeypatch.setenv(name, setting(name))
