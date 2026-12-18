"""ENSOBlue connector settings, read from the environment (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from jarvis.core.config import PROJECT_ROOT

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_DAILY_TOKENS = 150_000


def _number(name: str, default: float, minimum: float) -> float:
    raw = os.getenv(name, "").strip()
    value = float(raw) if raw else default
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class EnsoBlueSettings:
    url: str                      # e.g. http://ensoblue-host:3000 (the ENSOBlue frontend)
    token: str                    # ENSOBlue service token (never logged or returned)
    timeout_seconds: float        # ordinary calls
    slow_timeout_seconds: float   # ad-copy generation and marketplace syncs can take minutes
    claude_model: str
    daily_token_budget: int       # Claude tokens per UTC day for ENSOBlue questions
    db_path: Path                 # pending approvals
    protect_reads: bool           # GET /api/ensoblue/* also needs JARVIS_API_TOKEN

    @property
    def configured(self) -> bool:
        return bool(self.url and self.token)

    @classmethod
    def from_environment(cls) -> "EnsoBlueSettings":
        url = os.getenv("ENSOBLUE_URL", "").strip().rstrip("/")
        if url:
            parts = urlsplit(url)
            if parts.scheme not in {"http", "https"} or not parts.netloc:
                raise ValueError("ENSOBLUE_URL must look like http://host:3000")
        db_value = os.getenv("ENSOBLUE_DB", "").strip() or "data/ensoblue.db"
        db_path = Path(db_value)
        if not db_path.is_absolute():
            db_path = PROJECT_ROOT / db_path
        return cls(
            url=url,
            token=os.getenv("ENSOBLUE_API_TOKEN", "").strip(),
            timeout_seconds=_number("ENSOBLUE_TIMEOUT_SECONDS", 30, 1),
            slow_timeout_seconds=_number("ENSOBLUE_SLOW_TIMEOUT_SECONDS", 190, 10),
            claude_model=os.getenv("ENSOBLUE_CLAUDE_MODEL", "").strip() or DEFAULT_MODEL,
            daily_token_budget=int(_number("ENSOBLUE_DAILY_TOKEN_BUDGET", DEFAULT_DAILY_TOKENS, 0)),
            db_path=db_path,
            protect_reads=_flag("ENSOBLUE_PROTECT_READS", True),
        )
