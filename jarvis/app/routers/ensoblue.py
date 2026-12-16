"""
ENSOBlue connector API.

    GET  /api/ensoblue/status               connection, ENSOBlue health, pending approvals
    GET  /api/ensoblue/skills               what Jarvis can do with ENSOBlue, and which need approval
    GET  /api/ensoblue/summary              performance summary (no Claude, no cost)
    POST /api/ensoblue/ask                  {"question": "..."}: Claude answers using the skills
    GET  /api/ensoblue/pending?status=      proposed actions
    POST /api/ensoblue/pending/{id}/approve run a proposed action
    POST /api/ensoblue/pending/{id}/reject

Every POST needs JARVIS_API_TOKEN (the app-wide auth middleware). The GETs return
affiliate earnings data, so they need it too unless ENSOBLUE_PROTECT_READS=false.
"""

from __future__ import annotations

import hmac
import os
import threading
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from jarvis.app.auth import configured_token, presented_token
from jarvis.ensoblue import EnsoBlueClient, EnsoBlueError, EnsoBlueSettings
from jarvis.ensoblue.assistant import EnsoBlueAssistant, execute_approved
from jarvis.ensoblue.pending import PendingActions, PendingError
from jarvis.ensoblue.skills import SKILLS, performance_summary, platform_status


@dataclass
class EnsoBlueServices:
    settings: EnsoBlueSettings
    client: EnsoBlueClient
    pending: PendingActions
    assistant: EnsoBlueAssistant


# Set by app.main once Hermes is up: returns a TokenBudget for ENSOBlue questions, or None
BUDGET_FACTORY: Callable[[EnsoBlueSettings], Any] = lambda settings: None

_services: EnsoBlueServices | None = None
_services_lock = threading.Lock()


def _anthropic_client() -> Any:
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        return None
    from anthropic import Anthropic

    kwargs: dict[str, Any] = {"api_key": api_key}
    workspace_id = os.getenv("ANTHROPIC_WORKSPACE_ID", "").strip()
    if workspace_id:  # same as FRIDAY's ClaudeIntelligence
        kwargs["default_headers"] = {"anthropic-workspace-id": workspace_id}
    return Anthropic(**kwargs)


def build_services() -> EnsoBlueServices:
    settings = EnsoBlueSettings.from_environment()
    client = EnsoBlueClient(settings)
    pending = PendingActions(settings.db_path)
    assistant = EnsoBlueAssistant(settings, client, pending, _anthropic_client(), BUDGET_FACTORY(settings))
    return EnsoBlueServices(settings, client, pending, assistant)


def get_services() -> EnsoBlueServices:
    global _services
    with _services_lock:
        if _services is None:
            _services = build_services()
        return _services


def set_services(services: EnsoBlueServices | None) -> None:
    """Replace the services (tests), or None to rebuild from the environment on next use."""
    global _services
    with _services_lock:
        _services = services


def require_read_token(request: Request) -> None:
    """GETs carry earnings data: require the JARVIS token for them too (when one is configured)."""
    expected = configured_token()
    if expected is None or not get_services().settings.protect_reads:
        return
    given = presented_token(request)
    if given is None or not hmac.compare_digest(given, expected):
        raise HTTPException(status_code=401, detail="ENSOBlue data needs the API token",
                            headers={"WWW-Authenticate": "Bearer"})


router = APIRouter(prefix="/api/ensoblue", tags=["ensoblue"], dependencies=[Depends(require_read_token)])


class AskRequest(BaseModel):
    question: str
    source: str = "api"


def _ensoblue_call(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except EnsoBlueError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/status")
def status() -> dict:
    services = get_services()
    body: dict[str, Any] = {
        "configured": services.settings.configured,
        "url": services.settings.url or None,
        "claude_available": services.assistant.anthropic is not None,
        "model": services.settings.claude_model,
        "pending_approvals": services.pending.count_pending(),
    }
    if services.settings.configured:
        try:
            body["ensoblue"] = platform_status(services.client, {})
            body["reachable"] = True
        except EnsoBlueError as exc:
            body["reachable"], body["error"] = False, str(exc)
    budget = services.assistant.budget
    if budget is not None and hasattr(budget, "status"):
        body["token_budget"] = budget.status()
    return body


@router.get("/skills")
def skills() -> dict:
    return {"skills": [{"name": s.name, "tier": s.tier.value, "description": s.description}
                       for s in SKILLS.values()]}


@router.get("/summary")
def summary() -> dict:
    services = get_services()
    return _ensoblue_call(lambda: performance_summary(services.client, {}))


@router.post("/ask")
def ask(body: AskRequest) -> dict:
    services = get_services()
    return services.assistant.ask(body.question, requested_by=body.source[:32]).to_dict()


@router.get("/pending")
def pending(status: str | None = None, limit: int = 50) -> dict:
    try:
        items = get_services().pending.list(status, max(1, min(limit, 200)))
    except PendingError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"actions": items}


def _decide(action_id: int, approve: bool) -> dict:
    services = get_services()
    try:
        return services.pending.decide(
            action_id, approve, lambda skill, params: execute_approved(services.client, skill, params))
    except PendingError as exc:
        raise HTTPException(status_code=409 if "already" in str(exc) else 404, detail=str(exc))


@router.post("/pending/{action_id}/approve")
def approve(action_id: int) -> dict:
    return _decide(action_id, True)


@router.post("/pending/{action_id}/reject")
def reject(action_id: int) -> dict:
    return _decide(action_id, False)
