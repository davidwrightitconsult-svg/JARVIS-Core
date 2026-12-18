"""HTTP client for the ENSOBlue API, authenticated with the ENSOBlue service token."""

from __future__ import annotations

import re
from typing import Any

import httpx

from .config import EnsoBlueSettings


class EnsoBlueError(RuntimeError):
    """ENSOBlue could not be reached, refused the call, or returned an error."""

    def __init__(self, message: str, status: int | None = None, timed_out: bool = False):
        super().__init__(message)
        self.status = status
        # No answer in time: the request may still have been carried out
        self.timed_out = timed_out


class EnsoBlueClient:
    def __init__(self, settings: EnsoBlueSettings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self._transport = transport  # tests pass httpx.MockTransport

    @property
    def configured(self) -> bool:
        return self.settings.configured

    def _request(self, method: str, path: str, *, json: Any = None, params: dict | None = None,
                 timeout: float | None = None) -> Any:
        if not self.configured:
            raise EnsoBlueError("ENSOBlue is not configured: set ENSOBLUE_URL and ENSOBLUE_API_TOKEN")
        headers = {"Authorization": f"Bearer {self.settings.token}", "Accept": "application/json"}
        try:
            with httpx.Client(base_url=self.settings.url, headers=headers, transport=self._transport,
                              timeout=timeout or self.settings.timeout_seconds) as http:
                response = http.request(method, path, json=json, params=params)
        except httpx.TimeoutException as exc:
            raise EnsoBlueError(f"ENSOBlue did not answer within {timeout or self.settings.timeout_seconds:.0f} s; "
                                "it may still have done it: check ENSOBlue before retrying",
                                timed_out=True) from exc
        except httpx.HTTPError as exc:
            # The message names the error type only: never the headers (which hold the token)
            raise EnsoBlueError(f"Could not reach ENSOBlue at {self.settings.url} ({type(exc).__name__})") from exc

        try:
            body = response.json()
        except ValueError:
            body = None
        error = body.get("error") or body.get("message") or body.get("detail") if isinstance(body, dict) else None

        if response.status_code == 401:
            raise EnsoBlueError("ENSOBlue rejected the service token (check ENSOBLUE_API_TOKEN)", 401)
        if response.status_code == 403:
            raise EnsoBlueError(f"ENSOBlue does not allow this for Jarvis: {error or 'forbidden'}", 403)
        if response.status_code >= 400:
            raise EnsoBlueError(f"ENSOBlue returned HTTP {response.status_code}: {error or response.text[:200]}",
                                response.status_code)
        if body is None:
            raise EnsoBlueError("ENSOBlue returned a response that is not JSON", response.status_code)
        return body

    # ---- reads
    def health(self) -> dict:
        return self._request("GET", "/api/health")

    def products(self) -> list[dict]:
        return self._request("GET", "/api/admin/products").get("products", [])

    def product(self, product_id: int) -> dict:
        body = self._request("GET", f"/api/admin/products/{int(product_id)}")
        return body.get("product", body)

    def campaigns(self) -> list[dict]:
        return self._request("GET", "/api/campaigns").get("campaigns", [])

    def campaign(self, campaign_id: int) -> dict:
        return self._request("GET", f"/api/campaigns/{int(campaign_id)}")

    def marketplaces(self) -> list[dict]:
        """Every marketplace ENSOBlue syncs, with its setup and last sync."""
        return self._request("GET", "/api/marketplaces").get("marketplaces", [])

    def analytics(self) -> dict:
        return self._request("GET", "/api/analytics")

    def activity(self, limit: int = 50) -> list[dict]:
        return self._request("GET", "/api/activity", params={"limit": int(limit)}).get("activity", [])

    # ---- actions (Jarvis runs these only after the owner approves)
    def create_draft_campaign(self, fields: dict) -> dict:
        return self._request("POST", "/api/campaigns", json={**fields, "status": "Draft"})

    def run_marketplace_sync(self, key: str) -> dict:
        if not re.fullmatch(r"[a-z0-9-]{1,40}", key or ""):
            raise EnsoBlueError(f"Not a marketplace key: {key!r}")
        return self._request("POST", f"/api/marketplaces/{key}/sync", timeout=self.settings.slow_timeout_seconds)

    def generate_ad_copy(self, product: dict, audience: dict) -> dict:
        body = self._request("POST", "/ai/generate-campaign-content",
                             json={"product": product, "audience": audience, "content_types": ["ad_creative"]},
                             timeout=self.settings.slow_timeout_seconds)
        creative = (((body.get("data") or {}).get("content") or {}).get("ad_creative")) or {}
        if creative.get("error"):
            raise EnsoBlueError(f"ENSOBlue's AI service could not write the copy: {creative['error']}")
        return creative
