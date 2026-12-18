"""
ENSOBlue connector: Jarvis's access to the ENSOBlue affiliate-marketing platform.

ENSOBlue is a separate application on another server. Jarvis reaches it over HTTP
with a scoped service token; ENSOBlue itself enforces what that token may do
(read data, create Draft campaigns, run marketplace syncs, generate ad copy) and
records every call in its own activity log.

On this side:
- skills.py    what Jarvis can do with ENSOBlue, each marked READ or APPROVAL
- pending.py   APPROVAL skills are queued here and run only after the owner approves
- assistant.py Claude answers questions by calling READ skills and proposing APPROVAL ones

This package has no access to trading, risk, bankroll or execution code, and
nothing here can change them.
"""

from .client import EnsoBlueClient, EnsoBlueError
from .config import EnsoBlueSettings

__all__ = ["EnsoBlueClient", "EnsoBlueError", "EnsoBlueSettings"]
